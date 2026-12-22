"""An officer settles flagged fields or decides a Refer: all of it lands, or none of it."""

import threading
from collections.abc import Callable
from dataclasses import replace
from typing import Self

import pytest

from app.adapters.memory import InMemoryApplicationRepository, InMemoryUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.decision import Correction
from app.domain.evidence import FieldCheck, Verdict
from app.domain.facts import BadCorrection, facts_from
from app.domain.ports import ApplicationNotFound, ExtractionRecord, Job, StaleApplication
from app.domain.score import Outcome
from app.services.fields import fields_to_review
from app.services.pipeline import RetryPolicy, run_job
from app.services.review import Action, Answer, NotWaiting, decide_refer, settle_fields
from tests.unit.desk import NOW, Desk

S = ApplicationState
TAX_ID = "SYN-TIN-247-653-Q"  # what the pack states and the model read


def action(version: int, officer: str = "officer-1", reason: str = "read it on page 1") -> Action:
    return Action("app-1", version, officer, reason, NOW)


def settle(desk: Desk, act: Action, *answers: Answer) -> str:
    return settle_fields(desk.uow, desk.queue, desk.extractions, act, answers)


def waiting(*flagged: str, alerts: tuple[FieldCheck, ...] = ()) -> tuple[Desk, int]:
    desk = Desk()
    desk.extract(*flagged, alerts=alerts)
    return desk, desk.add(S.NEEDS_REVIEW_EXTRACTION)


def assert_untouched(desk: Desk, state: ApplicationState, version: int) -> None:
    application = desk.stored()
    assert (application.state, application.version) == (state, version), "it didn't move"
    assert len(application.history) == version, "no line in the audit log"
    with desk.uow:
        assert desk.uow.reviews.corrections("app-1") == (), "no correction saved"
        assert desk.uow.reviews.override("app-1") is None, "no override saved"
    assert desk.queue.jobs == [], "no job queued"


def test_settled_fields_go_to_scoring_with_what_changed_in_the_audit_log() -> None:
    desk, version = waiting("tax_id", "current_assets")
    answers = (
        Answer("tax_id", TAX_ID),
        Answer("current_assets", "190000", "USD"),
        Answer("incoterm", "CIF"),
    )

    job_id = settle(desk, action(version, reason="read them\non the pack"), *answers)

    last = desk.stored().history[-1]
    assert (last.to_state, last.actor, last.at) == (S.SCORING, "officer-1", NOW)
    assert last.reason == (
        "tax_id confirmed, current_assets corrected, incoterm corrected: read them on the pack"
    ), "one line: each field, whether it changed, and why"
    with desk.uow:
        saved = desk.uow.reviews.corrections("app-1")
    facts = facts_from(desk.extractions.get("app-1").result, saved)
    assert facts.current_assets is not None and facts.current_assets.amount == 190_000
    assert (facts.tax_id, facts.incoterm) == (TAX_ID, "CIF"), "what the scorecard will read"
    assert desk.queue.jobs == [(job_id, "app-1")], "a worker is asked to carry on"


class WatchedUnitOfWork(InMemoryUnitOfWork):
    is_open = False

    def __enter__(self) -> Self:
        self.is_open = True
        return super().__enter__()

    def __exit__(self, *args: object) -> None:
        super().__exit__(*args)
        self.is_open = False


def test_no_record_is_read_while_a_unit_of_work_is_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """In Postgres that takes a second connection, and a burst of officers would lock up."""
    uow = WatchedUnitOfWork()
    desk = Desk(uow=uow)
    desk.extract("tax_id")
    version = desk.add(S.NEEDS_REVIEW_EXTRACTION)
    read = desk.extractions.get

    def get(application_id: str) -> ExtractionRecord:
        assert not uow.is_open
        return read(application_id)

    monkeypatch.setattr(desk.extractions, "get", get)
    settle(desk, action(version), Answer("tax_id", TAX_ID))


def test_the_worker_carries_on_from_scoring() -> None:
    desk, version = waiting("tax_id")
    job_id = settle(desk, action(version), Answer("tax_id", TAX_ID))

    steps = {S.SCORING: lambda application_id: S.DECIDING}
    report = run_job(Job(job_id, "app-1"), desk.uow, steps, RetryPolicy())

    assert report.final_state is S.DECIDING, "the officer's job doesn't start from the beginning"


def test_a_month_the_model_missed_can_be_typed_in() -> None:
    missed = FieldCheck("monthly_inflows[6]", Verdict.QUOTE_NOT_FOUND)
    desk, version = waiting(alerts=(missed,))

    with pytest.raises(BadCorrection, match=r"monthly_inflows\[6\]"):
        settle(desk, action(version))
    settle(desk, action(version), Answer("monthly_inflows[6]", "31000.50", "USD"))

    assert "monthly_inflows[6] corrected" in desk.stored().history[-1].reason


def test_a_field_settled_once_is_not_asked_about_again() -> None:
    desk, version = waiting("tax_id", "current_assets")
    with desk.uow:
        fixed = Correction("tax_id", "SYN-TIN-1", None, "officer-0", "typed from page 1", NOW)
        desk.uow.reviews.add_corrections("app-1", [fixed])
        desk.uow.commit()

    left = fields_to_review(desk.extractions.get("app-1"), [fixed])
    settle(desk, action(version), Answer("current_assets", None), Answer("tax_id", "SYN-TIN-1"))

    assert left == ["current_assets"], "the officer already settled the tax ID"
    assert (
        desk.stored().history[-1].reason.startswith("current_assets corrected, tax_id confirmed")
    ), "compared with the officer's earlier value, not the model's"


def test_a_warning_about_the_pack_needs_a_reason_but_no_answer() -> None:
    warning = FieldCheck("addressed_to_model", Verdict.ADDRESSED_TO_MODEL, (0, 5), 1, "form.pdf")
    desk, version = waiting(alerts=(warning,))

    settle(desk, action(version, reason="a stray note, the totals match"))

    last = desk.stored().history[-1]
    assert last.reason == "no field changed: a stray note, the totals match"


@pytest.mark.parametrize(
    ("answers", "named"),
    [
        ([], "tax_id"),
        ([Answer("current_assets", "1", "USD")], "tax_id"),
        ([Answer("tax_id", "  ")], "tax_id"),
        ([Answer("tax_id", TAX_ID), Answer("tenor_days", "ninety")], "tenor_days"),
        ([Answer("tax_id", TAX_ID), Answer("invoice_total", "5")], "invoice_total"),
        ([Answer("tax_id", TAX_ID), Answer("invoice_total", "1e999999", "USD")], "invoice_total"),
        ([Answer("tax_id", TAX_ID), Answer("favourite_colour", "red")], "favourite_colour"),
        ([Answer("tax_id", TAX_ID), Answer("monthly_inflows[30]", "5", "USD")], "monthly_inflows"),
        ([Answer("tax_id", TAX_ID), Answer("tax_id", "SYN-OTHER")], "tax_id"),
        ([Answer("tax_id", "SYN-1\nDECIDED by worker")], "tax_id"),
        ([Answer("tax_id", "9" * 301)], "tax_id"),
    ],
    ids=[
        "no answer",
        "only another field",
        "blank",
        "not a number",
        "no currency",
        "absurd amount",
        "no such field",
        "a month the pack doesn't have",
        "answered twice",
        "a line break",
        "too long",
    ],
)
def test_a_bad_or_missing_answer_names_the_field_and_changes_nothing(
    answers: list[Answer], named: str
) -> None:
    desk, version = waiting("tax_id")

    with pytest.raises(BadCorrection, match=named):
        settle(desk, action(version), *answers)

    assert_untouched(desk, S.NEEDS_REVIEW_EXTRACTION, version)


def test_the_officers_call_finishes_a_refer() -> None:
    desk = Desk()
    desk.refer()
    version = desk.add(S.NEEDS_REVIEW_DECISION)

    override = decide_refer(desk.uow, action(version, reason="the bank confirmed"), Outcome.FUND)

    last = desk.stored().history[-1]
    assert (last.to_state, last.actor) == (S.DECIDED, "officer-1")
    assert last.reason == "Fund: the bank confirmed"
    with desk.uow:
        assert desk.uow.reviews.override("app-1") == override, "kept beside the decision"
    assert desk.decisions.get("app-1").proposed is Outcome.REFER, "the scorecard's answer stays"


type Act = Callable[[Desk, Action], object]


def call(desk: Desk, act: Action) -> object:
    return decide_refer(desk.uow, act, Outcome.DECLINE)


def answer(desk: Desk, act: Action) -> object:
    return settle(desk, act, Answer("tax_id", TAX_ID))


ACTS = [(answer, S.NEEDS_REVIEW_EXTRACTION), (call, S.NEEDS_REVIEW_DECISION)]


@pytest.mark.parametrize(("act", "right"), ACTS, ids=["extraction", "decision"])
def test_an_action_in_any_other_state_changes_nothing(act: Act, right: ApplicationState) -> None:
    for state in set(S) - {right}:
        desk = Desk()
        desk.extract("tax_id")
        version = desk.add(state)

        with pytest.raises(NotWaiting):
            act(desk, action(version))

        assert_untouched(desk, state, version)


@pytest.mark.parametrize(("act", "state"), ACTS, ids=["extraction", "decision"])
def test_an_officer_with_an_old_or_unknown_page_changes_nothing(
    act: Act, state: ApplicationState
) -> None:
    desk = Desk()
    desk.extract("tax_id")
    version = desk.add(state)

    with pytest.raises(StaleApplication):
        act(desk, action(version - 1))
    with pytest.raises(ApplicationNotFound):
        act(desk, replace(action(version), application_id="app-missing"))

    assert_untouched(desk, state, version)


@pytest.mark.parametrize(("act", "state"), ACTS, ids=["extraction", "decision"])
def test_two_officers_at_once_leave_one_answer(act: Act, state: ApplicationState) -> None:
    desk = Desk()
    desk.extract("tax_id")
    version = desk.add(state)
    start, outcomes = threading.Barrier(2), dict[str, str]()

    def officer(name: str) -> None:
        start.wait()
        try:
            act(desk, action(version, officer=name))
            outcomes[name] = "done"
        except StaleApplication:
            outcomes[name] = "stale"

    threads = [threading.Thread(target=officer, args=(name,)) for name in ("asha", "juma")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(outcomes.values()) == ["done", "stale"]
    (winner,) = [name for name, outcome in outcomes.items() if outcome == "done"]
    history = desk.stored().history
    assert [entry.actor for entry in history if entry.actor != "worker"] == [winner]
    with desk.uow:
        corrections = desk.uow.reviews.corrections("app-1")
        override = desk.uow.reviews.override("app-1")
    signed = [entry.actor for entry in (*corrections, override) if entry is not None]
    assert signed == [winner], "the second officer left no trace"
    assert len(desk.queue.jobs) == (1 if act is answer else 0)


def stale(self: InMemoryApplicationRepository, application: Application) -> None:
    """What a database does when two units of work read the same version: the later save fails."""
    raise StaleApplication(application.id)


@pytest.mark.parametrize(("act", "state"), ACTS, ids=["extraction", "decision"])
def test_losing_the_race_at_the_save_rolls_back_what_was_written(
    act: Act, state: ApplicationState, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk()
    desk.extract("tax_id")
    version = desk.add(state)

    with monkeypatch.context() as patch:
        patch.setattr(InMemoryApplicationRepository, "save", stale)
        with pytest.raises(StaleApplication):
            act(desk, action(version))

    assert_untouched(desk, state, version)
