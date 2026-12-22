"""The unit of work and its two repositories, in Postgres."""

import threading
from collections.abc import Sequence
from dataclasses import asdict
from itertools import groupby
from typing import Any, Self

from sqlalchemy import Connection, Engine, Row, Select, select, update
from sqlalchemy.dialects.postgresql import insert

from app.adapters.postgres.tables import applications, corrections, overrides, transitions
from app.domain.application import Application, ApplicationState, Transition
from app.domain.decision import Correction, Override
from app.domain.ports import (
    AlreadyOverridden,
    ApplicationAlreadyExists,
    ApplicationNotFound,
    StaleApplication,
)
from app.domain.score import Outcome


class PostgresApplicationRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def add(self, application: Application) -> None:
        # Not a plain insert: a refused one would end the caller's transaction.
        added = self._connection.execute(
            insert(applications)
            .values(id=application.id, state=application.state, version=application.version)
            .on_conflict_do_nothing()
            .returning(applications.c.id)
        )
        if added.first() is None:
            raise ApplicationAlreadyExists(application.id)
        self._append(application, already_stored=0)

    def get(self, id: str) -> Application:
        found = self._load(select(applications).where(applications.c.id == id))
        if not found:
            raise ApplicationNotFound(id)
        return found[0]

    def save(self, application: Application) -> None:
        same_id = applications.c.id == application.id
        saved = self._connection.execute(
            update(applications)
            .where(same_id, applications.c.version == application.version)
            .values(state=application.state, version=application.version + 1)
        )
        if saved.rowcount == 0:
            if self._connection.execute(select(applications.c.id).where(same_id)).first():
                raise StaleApplication(application.id)
            raise ApplicationNotFound(application.id)

        # The update locked the application, so nobody else is adding to its log now.
        log = self._connection.execute(
            select(transitions)
            .where(transitions.c.application_id == application.id)
            .order_by(transitions.c.position)
        )
        stored = tuple(_transition(row) for row in log)
        if application.history[: len(stored)] != stored:
            raise ValueError(f"{application.id}: a save can only add to the audit log")
        self._append(application, already_stored=len(stored))
        application.version += 1

    def list_recent(self, limit: int) -> list[Application]:
        return self._load(select(applications).order_by(applications.c.number.desc()).limit(limit))

    def _load(self, wanted: Select[Any]) -> list[Application]:
        # One statement, so a state and its audit log are always from the same moment.
        found = wanted.subquery()
        rows = self._connection.execute(
            select(found, transitions)
            .outerjoin(transitions, transitions.c.application_id == found.c.id)
            .order_by(found.c.number.desc(), transitions.c.position)
        )
        return [
            Application.restore(
                id, state, version, [_transition(row) for row in log if row.position is not None]
            )
            for (id, state, version), log in groupby(
                rows, key=lambda row: (row.id, ApplicationState(row.state), row.version)
            )
        ]

    def _append(self, application: Application, *, already_stored: int) -> None:
        new = [
            {"application_id": application.id, "position": position, **asdict(entry)}
            for position, entry in enumerate(application.history)
            if position >= already_stored
        ]
        if new:
            self._connection.execute(insert(transitions), new)


def _transition(row: Row[Any]) -> Transition:
    return Transition(
        from_state=ApplicationState(row.from_state),
        to_state=ApplicationState(row.to_state),
        actor=row.actor,
        reason=row.reason,
        at=row.at,
    )


class PostgresReviewRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def add_corrections(self, application_id: str, new: Sequence[Correction]) -> None:
        if new:
            rows = [{"application_id": application_id, **asdict(correction)} for correction in new]
            self._connection.execute(insert(corrections), rows)

    def corrections(self, application_id: str) -> tuple[Correction, ...]:
        rows = self._connection.execute(
            select(corrections)
            .where(corrections.c.application_id == application_id)
            .order_by(corrections.c.number)
        )
        return tuple(
            Correction(row.field, row.value, row.currency, row.actor, row.reason, row.at)
            for row in rows
        )

    def add_override(self, application_id: str, override: Override) -> None:
        added = self._connection.execute(
            insert(overrides)
            .values(application_id=application_id, **asdict(override))
            .on_conflict_do_nothing()
            .returning(overrides.c.application_id)
        )
        if added.first() is None:
            raise AlreadyOverridden(application_id)

    def override(self, application_id: str) -> Override | None:
        row = self._connection.execute(
            select(overrides).where(overrides.c.application_id == application_id)
        ).first()
        return Override(Outcome(row.outcome), row.actor, row.reason, row.at) if row else None


class _Block(threading.local):
    connection: Connection | None = None


class PostgresUnitOfWork:
    """One object serves every thread: each thread's `with` block has its own connection and
    transaction, so one block's rollback never touches another's work."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._block = _Block()

    @property
    def applications(self) -> PostgresApplicationRepository:
        return PostgresApplicationRepository(self._connection)

    @property
    def reviews(self) -> PostgresReviewRepository:
        return PostgresReviewRepository(self._connection)

    @property
    def _connection(self) -> Connection:
        if self._block.connection is None:
            raise RuntimeError("use the unit of work inside a `with` block")
        return self._block.connection

    def __enter__(self) -> Self:
        if self._block.connection is not None:
            raise RuntimeError("this thread is already inside a unit of work")
        self._block.connection = self._engine.connect()
        return self

    def __exit__(self, *args: object) -> None:
        connection, self._block.connection = self._connection, None
        connection.close()  # rolls back whatever wasn't committed

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()
