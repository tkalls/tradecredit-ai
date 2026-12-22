"""What the in-memory lock used to hide: several threads in the database at once."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import Engine

from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.ports import ApplicationNotFound, StaleApplication

S = ApplicationState


@pytest.fixture
def uow(engine: Engine) -> PostgresUnitOfWork:
    unit = PostgresUnitOfWork(engine)
    with unit:
        unit.applications.add(Application(id="app-1"))
        unit.commit()
    return unit


def test_two_saves_of_the_same_version_one_wins(uow: PostgresUnitOfWork) -> None:
    both_loaded = threading.Barrier(2)

    def move(actor: str) -> str:
        with uow:
            application = uow.applications.get("app-1")
            both_loaded.wait(timeout=10)
            application.move_to(S.PARSING, actor=actor, reason="picked up")
            try:
                uow.applications.save(application)
            except StaleApplication:
                return "stale"
            uow.commit()
            return actor

    with ThreadPoolExecutor() as pool:
        results = list(pool.map(move, ["worker-a", "worker-b"]))

    assert results.count("stale") == 1, "one save is refused"
    with uow:
        history = uow.applications.get("app-1").history
    (winner,) = [result for result in results if result != "stale"]
    assert [entry.actor for entry in history] == [winner], "and only the other one is on record"


def test_leaving_a_block_does_not_undo_another_threads_work(uow: PostgresUnitOfWork) -> None:
    def add_and_leave() -> None:
        with uow:
            uow.applications.add(Application(id="app-3"))

    with ThreadPoolExecutor() as pool, uow:
        uow.applications.add(Application(id="app-2"))
        pool.submit(add_and_leave).result(timeout=10)
        uow.commit()

    with uow:
        assert uow.applications.get("app-2").id == "app-2", "committed by its own block"
        with pytest.raises(ApplicationNotFound):
            uow.applications.get("app-3")


def test_a_load_never_sees_half_a_save(uow: PostgresUnitOfWork) -> None:
    round_trip = (S.PARSING, S.FAILED, S.RECEIVED)
    done = threading.Event()

    def keep_moving() -> None:
        try:
            for _ in range(40):
                for state in round_trip:
                    with uow:
                        application = uow.applications.get("app-1")
                        application.move_to(state, actor="test", reason="round and round")
                        uow.applications.save(application)
                        uow.commit()
        finally:
            done.set()

    with ThreadPoolExecutor() as pool:
        moving = pool.submit(keep_moving)
        while not done.is_set():
            with uow:
                uow.applications.list_recent(10)  # restore() raises if the state and log disagree
        moving.result()

    with uow:
        assert len(uow.applications.get("app-1").history) == 120


def test_the_repositories_only_exist_inside_a_block(engine: Engine) -> None:
    with pytest.raises(RuntimeError, match="inside a `with` block"):
        _ = PostgresUnitOfWork(engine).applications
