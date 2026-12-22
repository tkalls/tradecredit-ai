"""What the database itself has to guarantee: the right tables, and logs nobody can rewrite."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine

from app.adapters.postgres.tables import metadata


def test_the_migrations_build_exactly_the_tables_the_code_expects(migrated: Engine) -> None:
    with migrated.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_server_default": True})
        differences = compare_metadata(context, metadata)

    assert differences == [], "tables.py and migrations/ describe the same database"
