"""The tables. migrations/ creates them, and a test checks that the two agree."""

from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    func,
)

metadata = MetaData()


def _application_id() -> Column[str]:
    return Column("application_id", Text, ForeignKey("applications.id"), primary_key=True)


def _signed() -> list[Column[Any]]:
    """Who did it, why, and when."""
    return [
        Column("actor", Text, nullable=False),
        Column("reason", Text, nullable=False),
        Column("at", DateTime(timezone=True), nullable=False),
    ]


applications = Table(
    "applications",
    metadata,
    Column("id", Text, primary_key=True),
    Column("number", BigInteger, Identity(always=True), nullable=False, unique=True),  # add order
    Column("state", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# Append-only: a trigger refuses any change to a row in these three.
transitions = Table(
    "transitions",
    metadata,
    _application_id(),
    Column("position", Integer, primary_key=True, autoincrement=False),  # 0 is the first move
    Column("from_state", Text, nullable=False),
    Column("to_state", Text, nullable=False),
    *_signed(),
)
corrections = Table(
    "corrections",
    metadata,
    _application_id(),
    Column("number", BigInteger, Identity(always=True), primary_key=True),  # add order
    Column("field", Text, nullable=False),
    Column("value", Text),
    Column("currency", Text),
    *_signed(),
)
overrides = Table(
    "overrides",
    metadata,
    _application_id(),
    Column("outcome", Text, nullable=False),
    *_signed(),
)

# No foreign key from here on: files are stored before their application is, and the ports for
# jobs and records don't ask for one.
jobs = Table(
    "jobs",
    metadata,
    Column("id", Text, primary_key=True),
    Column("number", BigInteger, Identity(always=True), nullable=False, unique=True),  # add order
    Column("application_id", Text, nullable=False),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("leased_until", DateTime(timezone=True)),  # null until a worker takes it
)
# shortcut: the bytes sit in the table, fine for 20 MB files at demo volume; move them to S3
# behind the same port when backups get slow.
files = Table(
    "files",
    metadata,
    Column("application_id", Text, primary_key=True),
    Column("name", Text, primary_key=True),
    Column("data", LargeBinary, nullable=False),
)


def _records(name: str) -> Table:
    """One record per application, replaced when its stage runs again."""
    return Table(
        name,
        metadata,
        Column("application_id", Text, primary_key=True),
        # json, not jsonb: jsonb refuses a NUL, and an uploaded .txt can hold one.
        Column("record", JSON, nullable=False),
    )


parsed_documents = _records("parsed_documents")
extractions = _records("extractions")
scores = _records("scores")
decisions = _records("decisions")
