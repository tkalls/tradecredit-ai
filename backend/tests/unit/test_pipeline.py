"""run_job and parse_step, with in-memory fakes, a fixed rng, and a sleep that only records."""

import random

import pytest

from app.adapters.memory import InMemoryFileStorage, InMemoryParsedStore, InMemoryUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.documents import ParsedDocument, StoredFile
from app.domain.errors import PermanentError
from app.domain.ports import Job
from app.services.pipeline import RetryPolicy, Step, parse_step, run_job

S = ApplicationState
JOB = Job(id="job-1", application_id="app-1")
POLICY = RetryPolicy(max_attempts=3, base_seconds=1.0, cap_seconds=30.0)


def received(uow: InMemoryUnitOfWork) -> InMemoryUnitOfWork:
    with uow:
        uow.applications.add(Application(id=JOB.application_id))
        uow.commit()
    return uow


def stored(uow: InMemoryUnitOfWork) -> Application:
    with uow:
        return uow.applications.get(JOB.application_id)


def to_extracting(application_id: str) -> ApplicationState:
    return S.EXTRACTING


def flaky(failures: int, error: Exception) -> Step:
    calls = 0

    def step(application_id: str) -> ApplicationState:
        nonlocal calls
        calls += 1
        if calls <= failures:
            raise error
        return S.EXTRACTING

    return step


def run(uow: InMemoryUnitOfWork, step: Step, waits: list[float] | None = None) -> S:
    waits = waits if waits is not None else []
    report = run_job(
        JOB,
        uow,
        {S.PARSING: step},
        POLICY,
        sleep=waits.append,
        rng=random.Random(7),  # noqa: S311
    )
    return report.final_state


def test_a_job_moves_received_to_parsing_to_extracting() -> None:
    uow = received(InMemoryUnitOfWork())

    final = run(uow, to_extracting)

    assert final is S.EXTRACTING, "no EXTRACTING step yet, so the cook stops there"
    assert stored(uow).state is S.EXTRACTING, "the move was saved and committed"


def test_every_move_is_in_the_audit_log_with_the_job_id() -> None:
    uow = received(InMemoryUnitOfWork())

    run(uow, to_extracting)

    history = stored(uow).history
    assert [(t.from_state, t.to_state) for t in history] == [
        (S.RECEIVED, S.PARSING),
        (S.PARSING, S.EXTRACTING),
    ], "both moves are logged, in order"
    assert all(t.actor == "worker" and "job-1" in t.reason for t in history), "who and which job"


def test_a_flaky_step_is_retried_in_the_same_state() -> None:
    uow, waits = received(InMemoryUnitOfWork()), list[float]()

    final = run(uow, flaky(2, ConnectionError("timeout")), waits)

    assert final is S.EXTRACTING, "the third attempt worked"
    assert len(waits) == 2, "one wait before each retry"
    assert S.FAILED not in [t.to_state for t in stored(uow).history], "retries are not moves"


def test_retries_running_out_moves_to_failed() -> None:
    uow, waits = received(InMemoryUnitOfWork()), list[float]()

    final = run(uow, flaky(99, ConnectionError("still down")), waits)

    assert final is S.FAILED, "three attempts, then FAILED"
    assert len(waits) == 2, "no wait after the last attempt"
    assert "still down" in stored(uow).history[-1].reason, "the last error is the reason"


def test_a_permanent_error_fails_without_retrying() -> None:
    uow, waits = received(InMemoryUnitOfWork()), list[float]()

    final = run(uow, flaky(99, PermanentError("corrupt pack")), waits)

    assert final is S.FAILED, "a permanent error fails the stage"
    assert waits == [], "retrying can't fix it, so no waits"
    assert "corrupt pack" in stored(uow).history[-1].reason, "the error is the reason"


def test_an_error_with_no_message_still_gives_a_reason() -> None:
    uow = received(InMemoryUnitOfWork())

    run(uow, flaky(99, TimeoutError()))

    assert "TimeoutError" in stored(uow).history[-1].reason, "the error's type stands in"


def test_waits_grow_but_never_pass_the_cap() -> None:
    rng = random.Random(7)  # noqa: S311
    policy = RetryPolicy(base_seconds=1.0, cap_seconds=30.0)

    for attempt in range(11):
        ceiling = min(30.0, 2.0**attempt)
        wait = policy.delay(attempt, rng)
        assert 0 <= wait <= ceiling, f"attempt {attempt}: full jitter stays in [0, {ceiling}]"

    upper = max(policy.delay(10, rng) for _ in range(200))
    assert 15 < upper <= 30, "late attempts reach towards the cap but never past it"


def test_a_policy_needs_at_least_one_attempt() -> None:
    with pytest.raises(ValueError, match="at least one attempt"):
        RetryPolicy(max_attempts=0)


def test_the_report_has_one_timing_per_stage() -> None:
    uow = received(InMemoryUnitOfWork())
    steps: dict[ApplicationState, Step] = {
        S.PARSING: flaky(1, ConnectionError("blip")),
        S.EXTRACTING: lambda application_id: S.SCORING,
    }

    report = run_job(JOB, uow, steps, POLICY, sleep=lambda _: None, rng=random.Random(7))  # noqa: S311

    assert report.final_state is S.SCORING, "no SCORING step yet, so the cook stops there"
    assert [(t.state, t.attempts) for t in report.stages] == [
        (S.PARSING, 2),
        (S.EXTRACTING, 1),
    ], "one timing per stage, attempts summed inside it"
    assert all(t.wall_ms >= 0 and t.cpu_ms >= 0 for t in report.stages), "times are measured"


def test_a_stale_save_stops_the_job() -> None:
    uow = received(InMemoryUnitOfWork())

    def second_cook(application_id: str) -> ApplicationState:
        with uow:
            behind_your_back = uow.applications.get(application_id)
            uow.applications.save(behind_your_back)
            uow.commit()
        return S.EXTRACTING

    waits: list[float] = []
    final = run(uow, second_cook, waits)

    assert final is S.PARSING, "the worker's move was refused, so it stays where it was"
    assert stored(uow).state is S.PARSING, "nothing was overwritten"
    assert waits == [], "another cook has it: no retry"


def test_parse_step_keeps_the_text_of_every_file() -> None:
    storage, parsed = InMemoryFileStorage(), InMemoryParsedStore()
    storage.put("app-1", StoredFile(name="invoice.txt", data=b"Total: TZS 1,000.00"))
    storage.put("app-1", StoredFile(name="bank_statement.csv", data=b"date,amount\n"))

    class TextParser:
        def parse(self, file: StoredFile) -> ParsedDocument:
            return ParsedDocument(name=file.name, pages=(file.data.decode(),), parser="fake")

    next_state = parse_step(storage, TextParser(), parsed)("app-1")

    assert next_state is S.EXTRACTING, "parsed text goes on to extraction"
    assert [(d.name, d.pages) for d in parsed.get("app-1")] == [
        ("bank_statement.csv", ("date,amount\n",)),
        ("invoice.txt", ("Total: TZS 1,000.00",)),
    ], "every file's text is kept, in name order"


def test_no_documents_is_permanent() -> None:
    step = parse_step(InMemoryFileStorage(), TextParserNeverCalled(), InMemoryParsedStore())

    with pytest.raises(PermanentError, match="no documents"):
        step("app-1")


class TextParserNeverCalled:
    def parse(self, file: StoredFile) -> ParsedDocument:
        raise AssertionError("there is nothing to parse")
