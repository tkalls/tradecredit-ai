"""The Worker thread and the wired app: a submitted application gets picked up and cooked."""

import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app.adapters.fake_llm import FakeLLM
from app.adapters.memory import InMemoryJobQueue, InMemoryUnitOfWork
from app.domain.application import Application, ApplicationState
from app.services.pipeline import RetryPolicy, Step
from app.workers.loop import Worker

S = ApplicationState


def to_extracting(application_id: str) -> ApplicationState:
    return S.EXTRACTING


def kitchen(*application_ids: str) -> tuple[InMemoryUnitOfWork, InMemoryJobQueue]:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()
    with uow:
        for application_id in application_ids:
            uow.applications.add(Application(id=application_id))
        uow.commit()
    for application_id in application_ids:
        queue.enqueue(application_id)
    return uow, queue


def state_of(uow: InMemoryUnitOfWork, application_id: str) -> ApplicationState:
    with uow:
        return uow.applications.get(application_id).state


def test_the_worker_drains_the_rail() -> None:
    uow, queue = kitchen("app-1", "app-2")
    worker = Worker(queue, uow, {S.PARSING: to_extracting}, RetryPolicy())

    while worker.run_once():
        pass

    assert queue.take() is None, "the rail is empty"
    assert state_of(uow, "app-1") is S.EXTRACTING, "first ticket cooked"
    assert state_of(uow, "app-2") is S.EXTRACTING, "second ticket cooked"


def test_a_crashing_job_does_not_stop_the_worker() -> None:
    uow, queue = kitchen("app-2")
    queue.enqueue("app-missing")  # a ticket for an application that was never saved
    queue.jobs.reverse()
    steps: dict[ApplicationState, Step] = {S.PARSING: to_extracting}
    worker = Worker(queue, uow, steps, RetryPolicy())

    assert worker.run_once(), "the bad ticket was taken"
    assert worker.run_once(), "and the cook carried on with the next one"
    assert state_of(uow, "app-2") is S.EXTRACTING, "the good ticket was cooked"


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
