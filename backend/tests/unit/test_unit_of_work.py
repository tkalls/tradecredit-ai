"""Contract tests for UnitOfWork: a `with` block is all or nothing, in memory and in Postgres."""

from datetime import UTC, datetime

import pytest

from app.adapters.memory import InMemoryUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.decision import Correction, Override
from app.domain.ports import (
    AlreadyOverridden,
    ApplicationAlreadyExists,
    ApplicationNotFound,
    UnitOfWork,
)
from app.domain.score import Outcome

S = ApplicationState
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
FIXED = Correction("tax_id", "SYN-1", None, "officer-1", "read it on page 1", NOW)
BLANK = Correction("cash_margin", None, None, "officer-1", "the form leaves it out", NOW)
CALL = Override(Outcome.FUND, "officer-1", "the bank confirmed the total", NOW)


@pytest.fixture(params=["memory", "postgres"])
def uow(request: pytest.FixtureRequest) -> UnitOfWork:
    if request.param == "memory":
        return InMemoryUnitOfWork()
    return PostgresUnitOfWork(request.getfixturevalue("engine"))


def test_committed_work_is_kept(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))
        uow.commit()

    with uow:
        assert uow.applications.get("app-1").id == "app-1", "commit() keeps the new application"


def test_work_without_commit_is_thrown_away(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))

    with uow, pytest.raises(ApplicationNotFound):
        uow.applications.get("app-1")


def test_an_error_rolls_everything_back_and_still_reaches_the_caller(uow: UnitOfWork) -> None:
    with pytest.raises(RuntimeError, match="worker crashed"), uow:
        uow.applications.add(Application(id="app-1"))
        raise RuntimeError("worker crashed")

    with uow, pytest.raises(ApplicationNotFound):
        uow.applications.get("app-1")


def test_two_changes_are_all_or_nothing(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))
        uow.commit()

    with pytest.raises(RuntimeError), uow:
        app = uow.applications.get("app-1")
        app.move_to(S.PARSING, actor="worker-1", reason="picked up")
        uow.applications.save(app)
        uow.applications.add(Application(id="app-2"))
        raise RuntimeError("crash before commit")

    with uow:
        assert uow.applications.get("app-1").state is S.RECEIVED, "the saved move was undone"
        with pytest.raises(ApplicationNotFound):
            uow.applications.get("app-2")


def test_commit_is_a_safe_point_inside_the_block(uow: UnitOfWork) -> None:
    with pytest.raises(RuntimeError), uow:
        uow.applications.add(Application(id="app-1"))
        uow.commit()
        uow.applications.add(Application(id="app-2"))
        raise RuntimeError("crash after the first commit")

    with uow:
        assert uow.applications.get("app-1").id == "app-1", "work before commit() survives"
        with pytest.raises(ApplicationNotFound):
            uow.applications.get("app-2")


def test_rollback_undoes_work_since_the_last_commit(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))
        uow.rollback()
        with pytest.raises(ApplicationNotFound):
            uow.applications.get("app-1")


def test_what_an_officer_adds_lands_with_the_move_or_not_at_all(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))
        uow.commit()

    with pytest.raises(RuntimeError), uow:
        uow.reviews.add_corrections("app-1", [FIXED])
        uow.reviews.add_override("app-1", CALL)
        raise RuntimeError("crash before commit")

    with uow:
        assert uow.reviews.corrections("app-1") == (), "the correction went with the rollback"
        assert uow.reviews.override("app-1") is None, "so did the officer's call"


def test_a_refused_change_does_not_spoil_the_rest_of_the_block(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))
        uow.reviews.add_override("app-1", CALL)
        with pytest.raises(ApplicationAlreadyExists):
            uow.applications.add(Application(id="app-1"))
        with pytest.raises(AlreadyOverridden):
            uow.reviews.add_override("app-1", CALL)
        uow.applications.add(Application(id="app-2"))
        uow.commit()

    with uow:
        assert [app.id for app in uow.applications.list_recent(5)] == ["app-2", "app-1"]


def test_a_block_inside_a_block_is_refused(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))
        with pytest.raises(RuntimeError, match="already inside"), uow:
            pass
        uow.commit()

    with uow:
        assert uow.applications.get("app-1").id == "app-1", "the outer block carried on unharmed"


def test_corrections_append_and_the_officers_call_is_recorded_once(uow: UnitOfWork) -> None:
    with uow:
        uow.applications.add(Application(id="app-1"))
        uow.reviews.add_corrections("app-1", [FIXED, BLANK])
        uow.reviews.add_corrections("app-1", [])
        uow.reviews.add_corrections("app-1", [BLANK])
        uow.reviews.add_override("app-1", CALL)
        uow.commit()

    with uow:
        kept = uow.reviews.corrections("app-1")
        assert kept == (FIXED, BLANK, BLANK), "oldest first, none replaced"
        assert uow.reviews.override("app-1") == CALL
        with pytest.raises(AlreadyOverridden):
            uow.reviews.add_override("app-1", CALL)
