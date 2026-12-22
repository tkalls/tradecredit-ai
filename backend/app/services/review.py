"""What an officer can do to an application that waits for one: settle its flagged fields, or
decide a Refer.

Each action is one unit of work, so what the officer wrote and the move it causes land together
or not at all.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.domain.application import Application, ApplicationState
from app.domain.decision import Correction, Override
from app.domain.facts import BadCorrection, Fact, Money, read_correction
from app.domain.ports import ExtractionStore, JobQueue, StaleApplication, UnitOfWork
from app.domain.score import Outcome
from app.services.fields import facts_by_name, fields_to_review

MAX_VALUE_CHARS = 300
MAX_MAGNITUDE = 15  # "1e999999" is a valid Decimal, and writing it out takes a megabyte


class NotWaiting(Exception):
    """The application isn't in the state this action is for."""


@dataclass(frozen=True, slots=True)
class Action:
    """Who is acting on which application, why, and the version they were looking at."""

    application_id: str
    version: int
    officer: str
    reason: str
    at: datetime


@dataclass(frozen=True, slots=True)
class Answer:
    """What the officer says one field is. The value it already had means they confirm it."""

    field: str
    value: str | None  # None: the pack doesn't state it
    currency: str | None = None


def settle_fields(
    uow: UnitOfWork,
    queue: JobQueue,
    extractions: ExtractionStore,
    action: Action,
    answers: Sequence[Answer],
) -> str:
    """Save the officer's answers and send the application to SCORING. Returns the job's id.

    Raises BadCorrection, naming the field, for a bad value or a flagged field with no answer.
    """
    with uow:
        _waiting(uow, action, ApplicationState.NEEDS_REVIEW_EXTRACTION)
    # Between the two blocks, because inside one it needs a second database connection, and a burst
    # of officers would each hold one and wait for another. The second check covers the gap.
    record = extractions.get(action.application_id)
    with uow:
        application = _waiting(uow, action, ApplicationState.NEEDS_REVIEW_EXTRACTION)
        earlier = uow.reviews.corrections(application.id)
        before = facts_by_name(record, earlier)
        after = _read(answers, before)
        if ignored := [name for name in fields_to_review(record, earlier) if name not in after]:
            raise BadCorrection(f"{', '.join(ignored)}: flagged, so confirm or correct it")
        uow.reviews.add_corrections(
            application.id,
            [
                Correction(
                    answer.field,
                    answer.value,
                    answer.currency,
                    action.officer,
                    action.reason,
                    action.at,
                )
                for answer in answers
            ],
        )
        changes = [
            f"{name} {'confirmed' if fact == before[name] else 'corrected'}"
            for name, fact in after.items()
        ]
        what = ", ".join(changes) or "no field changed"
        _move(uow, application, ApplicationState.SCORING, action, what)
    # shortcut: a crash between the commit and this line leaves it in SCORING with no job, like
    # submit_application; put the job in the same transaction once the queue is a Postgres table.
    return queue.enqueue(application.id)


def decide_refer(uow: UnitOfWork, action: Action, outcome: Outcome) -> Override:
    """Record the officer's Fund or Decline beside the scorecard's Refer, and finish."""
    override = Override(outcome, action.officer, action.reason, action.at)
    with uow:
        application = _waiting(uow, action, ApplicationState.NEEDS_REVIEW_DECISION)
        uow.reviews.add_override(application.id, override)
        _move(uow, application, ApplicationState.DECIDED, action, outcome.capitalize())
    return override


def _waiting(uow: UnitOfWork, action: Action, state: ApplicationState) -> Application:
    application = uow.applications.get(action.application_id)
    if application.version != action.version:
        raise StaleApplication(application.id)
    if application.state is not state:
        raise NotWaiting(application.id)
    return application


def _read(answers: Sequence[Answer], known: Mapping[str, Fact]) -> dict[str, Fact]:
    """Each answered field as a fact. Raises BadCorrection for one that can't be used."""
    facts: dict[str, Fact] = {}
    for answer in answers:
        name, value = answer.field, answer.value or ""
        if name not in known:
            raise BadCorrection(f"{name}: no such field on this application")
        if name in facts:
            raise BadCorrection(f"{name}: answered twice")
        if len(value) > MAX_VALUE_CHARS or not value.isprintable():
            raise BadCorrection(f"{name}: one line of up to {MAX_VALUE_CHARS} characters")
        fact = read_correction(name, answer.value, answer.currency)
        if isinstance(fact, Money) and abs(fact.amount.adjusted()) > MAX_MAGNITUDE:
            raise BadCorrection(f"{name}: that amount is too large or too small")
        facts[name] = fact
    return facts


def _move(
    uow: UnitOfWork, application: Application, to: ApplicationState, action: Action, what: str
) -> None:
    # One line in the audit log, whatever line breaks the officer typed.
    reason = f"{what}: {' '.join(action.reason.split())}"
    application.move_to(to, actor=action.officer, reason=reason, at=action.at)
    uow.applications.save(application)
    uow.commit()
