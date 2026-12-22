"""The Worker thread and the wired app: a submitted application gets picked up and cooked."""

import threading
import time
from itertools import pairwise
from typing import Self

import pytest
from fastapi.testclient import TestClient

from app import main
from app.adapters.fake_llm import FakeLLM
from app.adapters.memory import InMemoryJobQueue, InMemoryUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.ports import Job, UnitOfWork
from app.services.pipeline import RetryPolicy, Step
from app.workers.loop import Worker

S = ApplicationState


def to_extracting(application_id: str) -> ApplicationState:
    return S.EXTRACTING


class Rail(InMemoryJobQueue):
    """A queue that writes down which jobs were reported done."""

    def __init__(self) -> None:
        super().__init__()
        self.finished: list[Job] = []

    def done(self, job: Job) -> None:
        self.finished.append(job)


class TakenBefore(Rail):
    """Every job it hands out has been taken before by workers that died."""

    def __init__(self, attempt: int) -> None:
        super().__init__()
        self.attempt = attempt

    def take(self) -> Job | None:
        job = super().take()
        return job and Job(job.id, job.application_id, self.attempt)


def kitchen(*application_ids: str) -> tuple[InMemoryUnitOfWork, Rail]:
    uow, queue = InMemoryUnitOfWork(), Rail()
    with uow:
        for application_id in application_ids:
            uow.applications.add(Application(id=application_id))
        uow.commit()
    for application_id in application_ids:
        queue.enqueue(application_id)
    return uow, queue


def stored(uow: UnitOfWork, application_id: str) -> Application:
    with uow:
        return uow.applications.get(application_id)


def state_of(uow: UnitOfWork, application_id: str) -> ApplicationState:
    return stored(uow, application_id).state


def left_in(uow: UnitOfWork, state: ApplicationState) -> None:
    """app-1, as a worker that died in this state left it."""
    with uow:
        uow.applications.add(Application(id="app-1", state=state))
        uow.commit()


def test_the_worker_drains_the_rail() -> None:
    uow, queue = kitchen("app-1", "app-2")
    worker = Worker(queue, uow, {S.PARSING: to_extracting}, RetryPolicy())

    while worker.run_once():
        pass

    assert queue.take() is None, "the rail is empty"
    assert state_of(uow, "app-1") is S.EXTRACTING, "first ticket cooked"
    assert state_of(uow, "app-2") is S.EXTRACTING, "second ticket cooked"
    assert [job.application_id for job in queue.finished] == ["app-1", "app-2"], "both reported"


def test_a_crashing_job_does_not_stop_the_worker() -> None:
    uow, queue = kitchen("app-2")
    queue.enqueue("app-missing")  # a ticket for an application that was never saved
    queue.jobs.reverse()
    steps: dict[ApplicationState, Step] = {S.PARSING: to_extracting}
    worker = Worker(queue, uow, steps, RetryPolicy())

    assert worker.run_once(), "the bad ticket was taken"
    assert worker.run_once(), "and the cook carried on with the next one"
    assert state_of(uow, "app-2") is S.EXTRACTING, "the good ticket was cooked"
    assert len(queue.finished) == 2, "nothing to cook on the bad one, so it doesn't come back"


def test_a_job_that_crashes_outside_a_stage_fails_its_application() -> None:
    uow, queue = kitchen("app-1")
    lost: dict[ApplicationState, Step] = {S.PARSING: lambda application_id: S.DECIDED}

    Worker(queue, uow, lost, RetryPolicy()).run_once()

    application = stored(uow, "app-1")
    assert application.state is S.FAILED, "not left in PARSING with nobody working on it"
    assert "cannot move from PARSING to DECIDED" in application.history[-1].reason, "and says why"
    assert len(queue.finished) == 1, "so the job is done"


@pytest.mark.parametrize("state", [S.PARSING, S.EXTRACTING, S.SCORING, S.DECIDING])
def test_a_job_whose_worker_died_carries_on_from_the_state_it_was_in(
    state: ApplicationState,
) -> None:
    uow, queue = InMemoryUnitOfWork(), Rail()
    left_in(uow, state)
    queue.enqueue("app-1")
    line = [S.PARSING, S.EXTRACTING, S.SCORING, S.DECIDING, S.DECIDED]
    cooked: list[ApplicationState] = []

    def step(here: ApplicationState, next_state: ApplicationState) -> Step:
        def cook(application_id: str) -> ApplicationState:
            cooked.append(here)
            return next_state

        return cook

    steps = {here: step(here, after) for here, after in pairwise(line)}
    Worker(queue, uow, steps, RetryPolicy()).run_once()

    assert state_of(uow, "app-1") is S.DECIDED
    assert cooked == line[line.index(state) : -1], "that stage again, then the rest, none earlier"


def test_the_third_attempt_is_still_a_real_one() -> None:
    uow, queue = InMemoryUnitOfWork(), TakenBefore(attempt=3)
    left_in(uow, S.PARSING)
    queue.enqueue("app-1")

    Worker(queue, uow, {S.PARSING: to_extracting}, RetryPolicy()).run_once()

    assert state_of(uow, "app-1") is S.EXTRACTING


@pytest.mark.parametrize("state", [S.RECEIVED, S.PARSING, S.EXTRACTING, S.SCORING, S.DECIDING])
def test_a_job_that_lost_three_workers_fails_its_application(state: ApplicationState) -> None:
    uow, queue = InMemoryUnitOfWork(), TakenBefore(attempt=4)
    left_in(uow, state)
    queue.enqueue("app-1")

    def never(application_id: str) -> ApplicationState:
        raise AssertionError("a fourth try")

    Worker(queue, uow, dict.fromkeys(S, never), RetryPolicy()).run_once()

    last = stored(uow, "app-1").history[-1]
    assert (last.to_state, last.actor) == (S.FAILED, "worker"), "a person has to look at it now"
    assert "3 workers stopped" in last.reason, "and the audit log says why"
    assert len(queue.finished) == 1


@pytest.mark.parametrize("state", [S.NEEDS_REVIEW_EXTRACTION, S.NEEDS_REVIEW_DECISION, S.DECIDED])
def test_giving_up_leaves_an_application_no_worker_has_alone(state: ApplicationState) -> None:
    uow, queue = InMemoryUnitOfWork(), TakenBefore(attempt=4)
    left_in(uow, state)
    queue.enqueue("app-1")

    Worker(queue, uow, {}, RetryPolicy()).run_once()

    assert state_of(uow, "app-1") is state, "the work was finished before the worker died"
    assert len(queue.finished) == 1


def test_a_job_that_could_not_be_failed_is_not_reported_done() -> None:
    class Unplugged(InMemoryUnitOfWork):
        def __enter__(self) -> Self:
            raise ConnectionError("the database is down")

    queue = Rail()
    queue.enqueue("app-1")

    with pytest.raises(ConnectionError):
        Worker(queue, Unplugged(), {}, RetryPolicy()).run_once()

    assert queue.finished == [], "its lease runs out and another worker picks it up"


def test_a_database_that_goes_away_does_not_end_the_worker() -> None:
    class Flaky(Rail):
        down = True

        def take(self) -> Job | None:
            if self.down:
                self.down = False
                raise ConnectionError("the database is down")
            return super().take()

    uow, queue = InMemoryUnitOfWork(), Flaky()
    left_in(uow, S.RECEIVED)
    queue.enqueue("app-1")
    cooked = threading.Event()

    def cook(application_id: str) -> ApplicationState:
        cooked.set()
        return S.EXTRACTING

    worker = Worker(queue, uow, {S.PARSING: cook}, RetryPolicy(), idle_seconds=0.01)
    worker.start()
    try:
        assert cooked.wait(timeout=5), "it tried again and found the job"
    finally:
        worker.stop()
        worker.join(timeout=5)


def test_the_wired_app_processes_a_submitted_application(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(main.steps, S.EXTRACTING)  # FakeLLM({}) has no answer; it would retry
    with TestClient(main.app) as client:
        files = [("files", ("notes.txt", b"synthetic", "text/plain"))]
        application_id = client.post("/applications", files=files).json()["application_id"]
        deadline = time.monotonic() + 2
        while state_of(main.uow, application_id) is S.RECEIVED and time.monotonic() < deadline:
            time.sleep(0.02)

        assert state_of(main.uow, application_id) is not S.RECEIVED, "a worker picked it up"


def test_the_wired_app_extracts_with_the_llm_the_environment_names() -> None:
    assert set(main.steps) == {S.PARSING, S.EXTRACTING, S.DECIDING}, "SCORING isn't wired"
    assert isinstance(main.llm, FakeLLM), "tests/conftest.py keeps every test off a real model"
