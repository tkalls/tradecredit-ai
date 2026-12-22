"""open_stores picks one home for everything, and Postgres is a home that survives a restart."""

import multiprocessing
import time
from multiprocessing.synchronize import Event

import pytest
from sqlalchemy import Engine, text

from app.adapters.memory import InMemoryJobQueue, InMemoryUnitOfWork
from app.adapters.stores import open_stores
from app.config import Settings
from app.domain.application import ApplicationState
from app.domain.documents import StoredFile
from app.services.applications import get_application, submit_application
from app.services.pipeline import RetryPolicy, Step
from app.workers.loop import Worker

S = ApplicationState
FILES = [StoredFile("invoice.txt", b"Total: TZS 1,000.00 (synthetic)")]


def settings(database_url: str = "") -> Settings:
    return Settings(anthropic_api_key="", model="", effort="", database_url=database_url)


def test_nothing_configured_means_in_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TC_DATABASE_URL", "")

    stores = open_stores(Settings.from_env())

    assert isinstance(stores.uow, InMemoryUnitOfWork)
    assert isinstance(stores.queue, InMemoryJobQueue)


def test_the_same_url_opens_the_same_data_after_a_restart(
    engine: Engine, database_url: str
) -> None:
    before = open_stores(settings(database_url))
    submitted = submit_application(before.uow, before.queue, before.storage, FILES)

    after = open_stores(settings(database_url))

    assert get_application(after.uow, submitted.application_id).state is S.RECEIVED
    assert after.storage.get(submitted.application_id, "invoice.txt") == FILES[0]
    job = after.queue.take()
    assert job is not None and job.id == submitted.job_id, "and its job still waits for a worker"


def cook_until_killed(database_url: str, extracting: Event) -> None:
    """A worker process that parses, then hangs in the middle of extraction."""

    def hang(application_id: str) -> ApplicationState:
        extracting.set()
        time.sleep(60)
        raise AssertionError("nobody killed this process")

    stores = open_stores(settings(database_url))
    steps: dict[ApplicationState, Step] = {
        S.PARSING: lambda application_id: S.EXTRACTING,
        S.EXTRACTING: hang,
    }
    Worker(stores.queue, stores.uow, steps, RetryPolicy()).run_once()


def test_a_killed_workers_application_is_finished_by_the_next_one(
    engine: Engine, database_url: str
) -> None:
    stores = open_stores(settings(database_url))
    submitted = submit_application(stores.uow, stores.queue, stores.storage, FILES)
    spawn = multiprocessing.get_context("spawn")
    extracting = spawn.Event()
    process = spawn.Process(target=cook_until_killed, args=(database_url, extracting))
    process.start()
    try:
        assert extracting.wait(timeout=30), "the worker got as far as extraction"
    finally:
        process.kill()
        process.join(timeout=10)

    steps: dict[ApplicationState, Step] = {
        S.EXTRACTING: lambda application_id: S.SCORING,
        S.SCORING: lambda application_id: S.DECIDING,
        S.DECIDING: lambda application_id: S.DECIDED,
    }
    worker = Worker(stores.queue, stores.uow, steps, RetryPolicy())
    dropped = get_application(stores.uow, submitted.application_id)
    assert dropped.state is S.EXTRACTING, "the dead worker left it in a working state"
    assert not worker.run_once(), "still leased, so nobody touches it yet"

    with engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET leased_until = now()"))
    assert worker.run_once(), "the lease ran out, so the job came back"

    finished = get_application(stores.uow, submitted.application_id)
    assert [entry.to_state for entry in finished.history] == [
        S.PARSING,
        S.EXTRACTING,
        S.SCORING,
        S.DECIDING,
        S.DECIDED,
    ], "finished from where it stopped, in one history"
    assert not worker.run_once(), "and the job is gone"
