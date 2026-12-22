"""What the review desk shows, put together from what each stage stored."""

from collections.abc import Callable, Set
from typing import Literal

from app.api.dependencies import Dependencies
from app.api.places import Pack
from app.api.schemas import (
    AlertOut,
    ApplicationDetail,
    ApplicationList,
    ApplicationSummary,
    CorrectionOut,
    DecisionOut,
    DocumentOut,
    FactorOut,
    FieldOut,
    HardStopOut,
    MoneyOut,
    OverrideOut,
    ReasonOut,
    ScoreOut,
    TransitionOut,
)
from app.domain.application import Application
from app.domain.decision import Correction, Decision, Override, final_outcome
from app.domain.evidence import FieldCheck, Verdict
from app.domain.extraction import (
    DateField,
    Evidence,
    ExtractedApplication,
    IntField,
    MoneyField,
    TextField,
)
from app.domain.facts import Fact, Money
from app.domain.policy import Policy
from app.domain.ports import ExtractionRecord
from app.domain.score import ScoreResult
from app.services.extract import PASSING
from app.services.fields import facts_by_name, field_label, fields_to_review

QUEUE_LENGTH = 100  # shortcut: only the newest are listed; add pages when a bank has more waiting
KINDS: dict[object, Literal["text", "int", "date", "money"]] = {
    TextField: "text",
    IntField: "int",
    DateField: "date",
    MoneyField: "money",
}
WARNINGS = {
    Verdict.ADDRESSED_TO_MODEL: "This page has text written to an AI. "
    "Read it before you confirm anything.",
}


def application_list(deps: Dependencies) -> ApplicationList:
    with deps.uow:
        rows = [
            (item, deps.uow.reviews.corrections(item.id), deps.uow.reviews.override(item.id))
            for item in deps.uow.applications.list_recent(QUEUE_LENGTH)
        ]
    return ApplicationList(items=[_summary(deps, *row) for row in rows])


def application_detail(deps: Dependencies, application_id: str) -> ApplicationDetail:
    """Raises ApplicationNotFound. A part is null, or an empty list, until its stage has run."""
    # The application first: if a worker saves meanwhile, the version sent is old and an action
    # on it is refused, rather than an officer signing for something they never saw.
    with deps.uow:
        application = deps.uow.applications.get(application_id)
        corrections = deps.uow.reviews.corrections(application_id)
        override = deps.uow.reviews.override(application_id)
    documents = _kept(deps.parsed.get, application_id) or []
    record = _kept(deps.extractions.get, application_id)
    score = _kept(deps.scores.get, application_id)
    decision = _kept(deps.decisions.get, application_id)
    pack = Pack(application_id, deps.storage, deps.pages, documents)
    fields = _fields(record, corrections, pack) if record else []
    names = {field.name for field in fields}
    return ApplicationDetail(
        id=application.id,
        state=application.state,
        version=application.version,
        history=[
            TransitionOut(
                from_=entry.from_state,
                to=entry.to_state,
                actor=entry.actor,
                reason=entry.reason,
                at=entry.at,
            )
            for entry in application.history
        ],
        documents=[DocumentOut(name=item.name, pages=len(item.pages)) for item in documents],
        fields=fields,
        alerts=_alerts(record, names, pack) if record else [],
        score=_score(score, names) if score else None,
        decision=_decision(decision, override, deps.policy, names) if decision else None,
    )


def _kept[T](get: Callable[[str], T], application_id: str) -> T | None:
    """What a store holds for this application, or None if that stage hasn't run."""
    try:
        return get(application_id)
    except KeyError:
        return None


def _summary(
    deps: Dependencies,
    application: Application,
    corrections: tuple[Correction, ...],
    override: Override | None,
) -> ApplicationSummary:
    record = _kept(deps.extractions.get, application.id)
    decision = _kept(deps.decisions.get, application.id)
    facts = facts_by_name(record, corrections) if record else {}
    asked = facts.get("requested_amount")
    return ApplicationSummary(
        id=application.id,
        state=application.state,
        applicant_name=_text(facts.get("applicant_name")),
        requested=MoneyOut(amount=f"{asked.amount:f}", currency=asked.currency)
        if isinstance(asked, Money)
        else None,
        outcome=(final_outcome(decision, override) or decision.proposed) if decision else None,
        updated_at=application.history[-1].at if application.history else None,
    )


def _fields(
    record: ExtractionRecord, corrections: tuple[Correction, ...], pack: Pack
) -> list[FieldOut]:
    checks: dict[str, FieldCheck] = {}
    for check in record.checks:  # a field can have several: the first that failed is the one shown
        if check.field not in checks or checks[check.field].verdict in PASSING:
            checks[check.field] = check
    evidence = _evidence(record.result)
    settled = {correction.field: correction for correction in corrections}
    waiting = fields_to_review(record, corrections)
    fields = []
    for name, fact in facts_by_name(record, corrections).items():
        place = pack.place(checks[name], evidence.get(name))
        schema = ExtractedApplication.model_fields.get(name)
        signed = settled.get(name)
        fields.append(
            FieldOut(
                name=name,
                label=field_label(name, pack.month(place)),
                kind=KINDS[schema.annotation] if schema else "money",  # a month
                value=_text(fact),
                currency=fact.currency if isinstance(fact, Money) else None,
                verdict=checks[name].verdict,
                needs_review=name in waiting,
                place=place,
                corrected=CorrectionOut.model_validate(signed, from_attributes=True)
                if signed
                else None,
            )
        )
    return fields


def _evidence(result: ExtractedApplication) -> dict[str, Evidence | None]:
    months = {f"monthly_inflows[{i}]": m.evidence for i, m in enumerate(result.monthly_inflows)}
    singles = [name for name in ExtractedApplication.model_fields if name != "monthly_inflows"]
    return {name: getattr(result, name).evidence for name in singles} | months


def _text(fact: Fact) -> str | None:
    if isinstance(fact, Money):
        return f"{fact.amount:f}"
    return None if fact is None else str(fact)


def _alerts(record: ExtractionRecord, names: Set[str], pack: Pack) -> list[AlertOut]:
    """Failed checks that aren't about one field."""
    return [
        AlertOut(
            verdict=check.verdict,
            message=WARNINGS.get(check.verdict)
            or f"Look at this before you confirm anything: {_words(check.verdict).lower()}.",
            place=pack.place(check, None),
        )
        for check in record.checks
        if check.verdict not in PASSING and check.field not in names
    ]


def _words(name: str) -> str:
    return name.replace("_", " ").capitalize()


def _to_open(fields: tuple[str, ...], names: Set[str]) -> list[str]:
    """The fields a click can open. A statement with no months gives "monthly_inflows", which isn't
    a field on the application."""
    return [name for name in fields if name in names]


def _score(score: ScoreResult, names: Set[str]) -> ScoreOut:
    return ScoreOut(
        outcome=score.outcome,
        score=score.score,
        hard_stops=[
            HardStopOut(
                rule=stop.rule,
                outcome=stop.outcome,
                clause=stop.clause,
                reason=stop.reason,
                fields=_to_open(stop.fields, names),
            )
            for stop in score.hard_stops
        ],
        factors=[
            FactorOut(
                name=factor.name,
                label=_words(factor.name),
                value=None if factor.value is None else f"{factor.value:f}",
                points=factor.points,
                max_points=factor.max_points,
                clause=factor.clause,
                reason=factor.reason,
                fields=_to_open(factor.fields, names),
            )
            for factor in score.factors
        ],
        missing=list(score.missing),
        version=score.version,
        scored_on=score.scored_on,
    )


def _decision(
    decision: Decision, override: Override | None, policy: Policy, names: Set[str]
) -> DecisionOut:
    reasons = []
    for reason in decision.reasons:
        clause = policy.get(reason.clause)  # the policy may have been rewritten since
        reasons.append(
            ReasonOut(
                text=reason.text,
                clause=reason.clause,
                clause_title=clause.title if clause else f"Clause {reason.clause}",
                clause_text=clause.text if clause else "This clause isn't in the policy any more.",
                fields=_to_open(reason.fields, names),
            )
        )
    return DecisionOut(
        proposed=decision.proposed,
        final=final_outcome(decision, override),
        reasons=reasons,
        memo=decision.memo,
        override=OverrideOut.model_validate(override, from_attributes=True) if override else None,
    )
