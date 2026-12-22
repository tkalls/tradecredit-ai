"""What the database itself has to guarantee: the right tables, and logs nobody can rewrite."""

from datetime import UTC, datetime

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.adapters.postgres.tables import metadata
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.decision import Correction, Override
from app.domain.score import Outcome

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


def test_the_migrations_build_exactly_the_tables_the_code_expects(migrated: Engine) -> None:
    with migrated.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_server_default": True})
        differences = compare_metadata(context, metadata)

    assert differences == [], "tables.py and migrations/ describe the same database"


@pytest.mark.parametrize("table", ["transitions", "corrections", "overrides"])
@pytest.mark.parametrize(
    "change",
    ["UPDATE {} SET reason = 'a nicer story'", "DELETE FROM {}", "TRUNCATE {}"],
    ids=["update", "delete", "truncate"],
)
def test_what_people_and_workers_signed_cannot_be_changed(
    engine: Engine, table: str, change: str
) -> None:
    uow = PostgresUnitOfWork(engine)
    application = Application(id="app-1")
    application.move_to(ApplicationState.PARSING, actor="worker", reason="picked up")
    with uow:
        uow.applications.add(application)
        uow.reviews.add_corrections(
            "app-1", [Correction("tax_id", "SYN-1", None, "officer-1", "page 1", NOW)]
        )
        uow.reviews.add_override("app-1", Override(Outcome.FUND, "officer-1", "bank called", NOW))
        uow.commit()

    with pytest.raises(DBAPIError, match=f"{table} is append-only"), engine.begin() as connection:
        connection.execute(text(change.format(table)))

    with engine.connect() as connection:
        reasons = connection.execute(text(f"SELECT reason FROM {table}")).scalars().all()  # noqa: S608
    assert len(reasons) == 1 and reasons != ["a nicer story"], "the line is still there, unchanged"


def test_a_failed_query_does_not_repeat_what_was_in_it(engine: Engine) -> None:
    uow = PostgresUnitOfWork(engine)
    call = Override(Outcome.FUND, "officer-1", "words from a borrower's file", NOW)

    with pytest.raises(DBAPIError) as failed, uow:
        uow.reviews.add_override("app-never-added", call)

    assert "borrower" not in str(failed.value), "errors end up in logs and audit reasons"
