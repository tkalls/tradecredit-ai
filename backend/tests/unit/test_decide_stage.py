"""The decide stage: which reasons a decision gives, what its memo says, and where it goes next."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.adapters.memory import InMemoryDecisionStore, InMemoryScoreStore, InMemoryUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.errors import PermanentError
from app.domain.policy import Clause, Policy
from app.domain.ports import Job
from app.domain.score import Factor, HardStop, Outcome, ScoreResult
from app.services.decide import decide, decide_step
from app.services.pipeline import RetryPolicy, run_job

S = ApplicationState
POLICY: Policy = {
    id: Clause(id, f"Clause {id}", "Synthetic policy text.")
    for id in ("2.1", "2.2", "2.3", "3.1", "3.2", "3.3", "3.4", "3.7", "4.1", "4.2", "4.3", "4.5")
}
SANCTIONED = HardStop(
    "sanctioned_supplier",
    Outcome.DECLINE,
    "2.2",
    "The supplier is on the list.",
    ("supplier_name",),
)
ABOVE_INVOICE = HardStop(
    "request_above_invoice",
    Outcome.REFER,
    "2.3",
    "The form asks for USD 48,000.00 but the invoice is for USD 42,000.00.",
    ("requested_amount", "invoice_total"),
)
NO_TAX_ID = HardStop("missing_kyc", Outcome.REFER, "2.1", "The pack gives no tax ID.", ("tax_id",))


def factor(name: str, points: int, most: int, clause: str, value: str | None = "1.0") -> Factor:
    measured = None if value is None else Decimal(value)
    return Factor(name, measured, points, most, clause, f"About the {name}.", (name,))


COVER = factor("debt_service_coverage", 25, 25, "3.1")
INFLOWS = factor("inflows_to_request", 11, 20, "3.2")
RATIO = factor("current_ratio", 12, 15, "3.3")
YEARS = factor("years_trading", 14, 15, "3.4")
UNKNOWN_RATIO = Factor(
    "current_ratio",
    None,
    0,
    15,
    "3.3",
    "The pack doesn't state current assets.",
    ("current_assets",),
)


def scored(outcome: Outcome, score: int = 62, **parts: Any) -> ScoreResult:
    whole = {"hard_stops": (), "factors": (COVER, INFLOWS, RATIO, YEARS), "missing": (), **parts}
    return ScoreResult("app-1", outcome, score, version="1", scored_on=date(2026, 12, 22), **whole)


def clauses(score: ScoreResult) -> list[str]:
    return [reason.clause for reason in decide(score, POLICY).reasons]


def test_reasons_go_hard_stops_then_missing_facts_then_what_cost_the_most() -> None:
    score = scored(
        Outcome.REFER,
        hard_stops=(ABOVE_INVOICE,),
        factors=(YEARS, COVER, INFLOWS, UNKNOWN_RATIO),
        missing=("current_assets",),
    )

    decision = decide(score, POLICY)

    assert clauses(score) == ["2.3", "3.7", "3.2", "3.4"], (
        "the stop, the gap, then 9 points lost before 1; full marks on cover aren't a reason"
    )
    assert decision.reasons[0].fields == ("requested_amount", "invoice_total"), "to open on a page"
    assert decision.proposed is Outcome.REFER, "the scorecard's outcome, untouched"


@pytest.mark.parametrize(
    ("score", "first"),
    [
        (scored(Outcome.DECLINE, hard_stops=(ABOVE_INVOICE, SANCTIONED)), ["2.2", "2.3"]),
        (scored(Outcome.FUND, 90), ["4.1", "3.1", "3.4", "3.3"]),
        (scored(Outcome.REFER), ["4.2", "3.2", "3.3", "3.4"]),
        (scored(Outcome.DECLINE, 30, hard_stops=(ABOVE_INVOICE,)), ["4.3", "2.3"]),
        (scored(Outcome.DECLINE, 9, missing=("invoice_total",)), ["4.3", "4.5", "3.7"]),
    ],
    ids=["declining stop", "fund", "between the bands", "declined on points", "even if complete"],
)
def test_what_settled_the_outcome_comes_first(score: ScoreResult, first: list[str]) -> None:
    assert clauses(score)[: len(first)] == first


def test_a_missing_fact_is_explained_once_in_words_that_are_true() -> None:
    def gap(name: str, *fields: str) -> Factor:
        return Factor(name, None, 0, 10, "3.1", "There is no exchange rate for ZZZ.", fields)

    score = scored(
        Outcome.REFER,
        factors=(
            gap("debt_service_coverage", "operating_income", "annual_debt_service"),
            gap("current_ratio", "current_assets", "current_liabilities"),
            Factor(
                "inflows_to_request",
                None,
                0,
                20,
                "3.2",
                "The bank statement shows 1 months and the scorecard needs 6.",
                ("monthly_inflows[0]", "requested_amount"),
            ),
        ),
        missing=("supplier_country", "operating_income", "current_assets", "monthly_inflows"),
    )

    decision = decide(score, POLICY)
    reasons = decision.reasons

    assert [(reason.text, reason.fields) for reason in reasons] == [
        ("There is no exchange rate for ZZZ.", ("operating_income", "current_assets")),
        (
            "The bank statement shows 1 months and the scorecard needs 6.",
            ("monthly_inflows[0]",),
        ),
        ("The supplier country is missing or can't be used.", ("supplier_country",)),
    ], "the factor knows why; a stated figure is never called blank"
    assert {reason.clause for reason in reasons} == {"3.7"}
    assert decision.memo.endswith(
        "a correction to the supplier country, operating income, current assets or bank inflow."
    )


def test_a_clause_the_policy_does_not_have_fails_for_good() -> None:
    without = {id: clause for id, clause in POLICY.items() if id != "3.2"}

    with pytest.raises(PermanentError, match=r"3\.2"):
        decide(scored(Outcome.REFER), without)


@pytest.mark.parametrize(
    ("score", "memo"),
    [
        (
            scored(Outcome.REFER, 71, hard_stops=(ABOVE_INVOICE,)),
            "Refer: a credit officer decides. The form asks for USD 48,000.00 but the invoice is "
            "for USD 42,000.00 (clause 2.3). The score is 71 out of 100. What could change this: "
            "a correction to the amount requested or invoice total.",
        ),
        (
            scored(
                Outcome.REFER,
                hard_stops=(NO_TAX_ID,),
                factors=(COVER, UNKNOWN_RATIO),
                missing=("current_assets", "invoice_total"),
            ),
            "Refer: a credit officer decides. The pack gives no tax ID (clause 2.1). The pack "
            "doesn't state current assets (clause 3.7). The invoice total is missing or can't be "
            "used (clause 3.7). The score is 62 out of 100. What could change this: a correction "
            "to the tax ID, current assets or invoice total.",
        ),
        (
            scored(
                Outcome.DECLINE,
                hard_stops=(SANCTIONED,),
                factors=(UNKNOWN_RATIO,),
                missing=("current_assets",),
            ),
            "Decline. The supplier is on the list (clause 2.2). The score is 62 out of 100. What "
            "could change this: a correction to the supplier.",
        ),
        (
            scored(Outcome.DECLINE, 40, hard_stops=(ABOVE_INVOICE,), factors=(INFLOWS, RATIO)),
            "Decline. The score is below the level an officer can consider (clause 4.3). About the "
            "inflows_to_request (clause 3.2). About the current_ratio (clause 3.3). The score is "
            "40 out of 100. What could change this: a better result on inflows to request or "
            "current ratio.",
        ),
        (
            scored(Outcome.FUND, 90, factors=(COVER,)),
            "Fund. The score reaches the level we fund, no hard stop applies and nothing is "
            "missing (clause 4.1). About the debt_service_coverage (clause 3.1). The score is 90 "
            "out of 100. It rests most on debt service coverage, so a change there matters most.",
        ),
    ],
    ids=["hard stop", "missing facts", "declining stop", "declined on points", "fund"],
)
def test_the_memo_says_why_the_score_and_what_could_change_it(
    score: ScoreResult, memo: str
) -> None:
    assert decide(score, POLICY).memo == memo


@pytest.mark.parametrize(
    ("score", "ends_in"),
    [
        (scored(Outcome.FUND, 90), S.DECIDED),
        (scored(Outcome.DECLINE, 20), S.DECIDED),
        (scored(Outcome.REFER), S.NEEDS_REVIEW_DECISION),
    ],
    ids=["fund", "decline", "refer"],
)
def test_the_worker_stores_the_decision_and_only_a_refer_waits(
    score: ScoreResult, ends_in: ApplicationState
) -> None:
    uow, scores, decisions = InMemoryUnitOfWork(), InMemoryScoreStore(), InMemoryDecisionStore()
    scores.put(score)
    with uow:
        uow.applications.add(Application("app-1", S.DECIDING))
        uow.commit()

    steps = {S.DECIDING: decide_step(scores, decisions, POLICY)}
    report = run_job(Job("job-1", "app-1"), uow, steps, RetryPolicy())

    assert report.final_state is ends_in
    assert decisions.get("app-1") == decide(score, POLICY), "kept for the review desk"
    with uow:
        why = uow.applications.get("app-1").history[-1].reason
    first = decide(score, POLICY).reasons[0].text
    assert why == f"job job-1: {score.outcome.capitalize()}, score {score.score}. {first}", (
        "the audit log says what was decided and why, in words"
    )
