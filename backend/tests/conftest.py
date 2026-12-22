"""Settings every test runs under, and a real Postgres for the tests that ask for one."""

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, make_url, text

from app.adapters.postgres.engine import open_engine
from app.adapters.postgres.tables import metadata

# app.main builds its LLM from the environment on import; unit tests must never reach a real model.
os.environ["TC_LLM_PROVIDER"] = "fake"
# It builds its stores the same way; no test may write to the database this shell points at.
os.environ.pop("TC_DATABASE_URL", None)

BACKEND = Path(__file__).parent.parent
NO_POSTGRES = "no Postgres: put initdb on PATH, or set TC_TEST_PG_BIN or TC_TEST_DATABASE_URL"


@contextmanager
def temporary_cluster(programs: Path) -> Iterator[str]:
    """A Postgres of our own on a socket in a temp folder, stopped and deleted afterwards."""
    with tempfile.TemporaryDirectory(prefix="tc-pg-") as folder:
        data = f"{folder}/data"
        environment = {**os.environ, "LC_ALL": "C"}  # on macOS the server won't start without it

        def run(program: str, *arguments: str) -> None:
            subprocess.run(  # noqa: S603
                [programs / program, "-D", data, *arguments],
                env=environment,
                check=True,
                stdout=subprocess.DEVNULL,
            )

        run("initdb", "-U", "postgres", "--auth=trust", "--encoding=UTF8", "--no-sync")
        try:
            options = f"-h '' -k {folder} -F"  # no network, socket in the folder, no fsync
            run("pg_ctl", "start", "-w", "-l", f"{folder}/log", "-o", options)
            yield f"postgresql://postgres@/postgres?host={folder}"
        finally:
            if Path(data, "postmaster.pid").exists():
                run("pg_ctl", "stop", "-w", "-m", "immediate")


@contextmanager
def postgres_server() -> Iterator[str]:
    if url := os.environ.get("TC_TEST_DATABASE_URL"):
        yield url
    elif initdb := shutil.which("initdb", path=os.environ.get("TC_TEST_PG_BIN") or None):
        with temporary_cluster(Path(initdb).parent) as url:
            yield url
    elif os.environ.get("CI"):
        pytest.fail(NO_POSTGRES)  # a skip here would let CI pass without testing any of it
    else:
        pytest.skip(NO_POSTGRES)


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A new database, built by the migrations. Whatever else is on the server isn't touched."""
    with postgres_server() as server:
        name = f"tc_test_{uuid.uuid4().hex[:8]}"
        admin = create_engine(
            make_url(server).set(drivername="postgresql+psycopg"), isolation_level="AUTOCOMMIT"
        )
        with admin.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {name}"))
        try:
            url = make_url(server).set(database=name).render_as_string(hide_password=False)
            subprocess.run(  # noqa: S603
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=BACKEND,
                env={**os.environ, "TC_DATABASE_URL": url},
                check=True,
            )
            yield url
        finally:
            with admin.connect() as connection:
                connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
            admin.dispose()


@pytest.fixture(scope="session")
def migrated(database_url: str) -> Iterator[Engine]:
    engine = open_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def engine(migrated: Engine) -> Engine:
    """The test database with every table empty."""
    with migrated.begin() as connection:
        # The append-only triggers refuse TRUNCATE too. This turns them off for one transaction.
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(text(f"TRUNCATE {', '.join(metadata.tables)} RESTART IDENTITY"))
    return migrated
