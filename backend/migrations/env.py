"""Alembic runs this. The database is the one TC_DATABASE_URL names, the same as the app's."""

from alembic import context

from app.adapters.postgres.engine import open_engine
from app.adapters.postgres.tables import metadata
from app.config import Settings

url = Settings.from_env().database_url
if not url:
    raise SystemExit("set TC_DATABASE_URL to the database to migrate")

with open_engine(url).connect() as connection:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
