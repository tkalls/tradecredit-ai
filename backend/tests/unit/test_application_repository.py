"""Contract tests for ApplicationRepository: memory and Postgres must pass the same tests."""

from collections.abc import Iterator
from datetime import timedelta

import pytest

from app.adapters.memory import InMemoryApplicationRepository
from app.adapters.postgres.unit_of_work import PostgresApplicationRepository
from app.domain.application import Application, ApplicationState
from app.domain.ports import (
    ApplicationAlreadyExists,
    ApplicationNotFound,
    ApplicationRepository,
    StaleApplication,
)

S = ApplicationState


@pytest.fixture(params=["memory", "postgres"])
def repo(request: pytest.FixtureRequest) -> Iterator[ApplicationRepository]:
    if request.param == "memory":
        yield InMemoryApplicationRepository()
        return
    with request.getfixturevalue("engine").connect() as connection:
        yield PostgresApplicationRepository(connection)


def test_get_returns_what_was_added(repo: ApplicationRepository) -> None:
    repo.add(Application(id="app-1"))

    loaded = repo.get("app-1")

    assert loaded.id == "app-1", "the loaded application keeps its id"
    assert loaded.state is S.RECEIVED, "a new application starts in RECEIVED"


def test_get_unknown_id_raises(repo: ApplicationRepository) -> None:
    with pytest.raises(ApplicationNotFound):
        repo.get("nope")


def test_add_twice_raises(repo: ApplicationRepository) -> None:
    repo.add(Application(id="app-1"))

    with pytest.raises(ApplicationAlreadyExists):
        repo.add(Application(id="app-1"))


def test_save_never_added_raises(repo: ApplicationRepository) -> None:
    with pytest.raises(ApplicationNotFound):
        repo.save(Application(id="ghost"))


def test_a_move_is_kept_only_after_save(repo: ApplicationRepository) -> None:
    repo.add(Application(id="app-1"))
    app = repo.get("app-1")

    app.move_to(S.PARSING, actor="worker-1", reason="picked up")
    assert repo.get("app-1").state is S.RECEIVED, "an unsaved move must not leak into storage"

    repo.save(app)
    reloaded = repo.get("app-1")
    assert reloaded.state is S.PARSING, "save() stores the new state"
    assert reloaded.history == app.history, "and the audit log with it: who, why and when"
    assert reloaded.history[0].at.utcoffset() == timedelta(0), "in UTC, wherever the server is"


def test_changing_the_object_passed_to_add_does_not_change_storage(
    repo: ApplicationRepository,
) -> None:
    app = Application(id="app-1")
    repo.add(app)

    app.move_to(S.PARSING, actor="worker-1", reason="picked up")

    assert repo.get("app-1").state is S.RECEIVED, "add() must store a copy, not the caller's object"


def test_each_save_bumps_the_version(repo: ApplicationRepository) -> None:
    repo.add(Application(id="app-1"))
    app = repo.get("app-1")
    start = app.version

    app.move_to(S.PARSING, actor="worker-1", reason="picked up")
    repo.save(app)
    assert app.version == start + 1, "save() bumps the version on the caller's object"

    app.move_to(S.EXTRACTING, actor="worker-1", reason="parsed")
    repo.save(app)
    assert repo.get("app-1").version == start + 2, "and on the stored copy"


def test_second_worker_saving_a_stale_copy_is_refused(repo: ApplicationRepository) -> None:
    repo.add(Application(id="app-1"))
    worker_a = repo.get("app-1")
    worker_b = repo.get("app-1")

    worker_a.move_to(S.PARSING, actor="worker-a", reason="picked up")
    repo.save(worker_a)

    worker_b.move_to(S.PARSING, actor="worker-b", reason="picked up")
    with pytest.raises(StaleApplication):
        repo.save(worker_b)

    stored = repo.get("app-1")
    assert [t.actor for t in stored.history] == ["worker-a"], "only the first save counts"


def test_a_save_can_only_add_to_the_audit_log(repo: ApplicationRepository) -> None:
    repo.add(Application(id="app-1"))
    app = repo.get("app-1")
    app.move_to(S.PARSING, actor="worker-1", reason="picked up")
    repo.save(app)

    forged = Application(id="app-1", version=app.version)
    forged.move_to(S.PARSING, actor="worker-1", reason="a nicer story")
    with pytest.raises(ValueError, match="audit log"):
        repo.save(forged)


def test_an_application_can_be_added_with_moves_already_made(repo: ApplicationRepository) -> None:
    app = Application(id="app-1")
    app.move_to(S.PARSING, actor="worker-1", reason="picked up")

    repo.add(app)

    assert repo.get("app-1").history == app.history, "add() stores the audit log too"


def test_list_recent_gives_the_last_added_first_and_stops_at_the_limit(
    repo: ApplicationRepository,
) -> None:
    for number in (1, 2, 3):
        repo.add(Application(id=f"app-{number}"))
    first = repo.get("app-1")
    first.move_to(ApplicationState.PARSING, actor="worker-1", reason="picked up")
    repo.save(first)

    assert [app.id for app in repo.list_recent(2)] == ["app-3", "app-2"], "a save doesn't reorder"
    assert repo.list_recent(10)[-1].state is ApplicationState.PARSING, "with their latest state"
