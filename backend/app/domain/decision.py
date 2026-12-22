"""The decision on an application, and what a person adds to it.

The machine's decision is never edited. An officer's call sits beside it, so the record always
shows both what the scorecard said and who decided otherwise.
"""

from dataclasses import dataclass
from datetime import datetime

from app.domain.score import Outcome


@dataclass(frozen=True, slots=True)
class Reason:
    text: str
    clause: str
    fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Decision:
    """What the scorecard's result means for this application, with the memo that explains it."""

    application_id: str
    proposed: Outcome
    reasons: tuple[Reason, ...]
    memo: str

    def __post_init__(self) -> None:
        if not self.reasons:
            raise ValueError("a decision needs at least one reason")


def _check_signed(actor: str, reason: str, at: datetime) -> None:
    if not actor.strip() or not reason.strip():
        raise ValueError("a person's change needs their name and a reason")
    if at.utcoffset() is None:
        raise ValueError("audit times must carry a timezone")


@dataclass(frozen=True, slots=True)
class Correction:
    """One field an officer checked. The same value again means they confirmed it."""

    field: str  # "invoice_total", "monthly_inflows[2]"
    value: str | None  # plain text, as extraction gives it; None: the pack doesn't state it
    currency: str | None
    actor: str
    reason: str
    at: datetime

    def __post_init__(self) -> None:
        _check_signed(self.actor, self.reason, self.at)


@dataclass(frozen=True, slots=True)
class Override:
    """The credit officer's call on a Refer."""

    outcome: Outcome
    actor: str
    reason: str
    at: datetime

    def __post_init__(self) -> None:
        _check_signed(self.actor, self.reason, self.at)
        if self.outcome is Outcome.REFER:
            raise ValueError("the officer's call is Fund or Decline")


def final_outcome(decision: Decision, override: Override | None) -> Outcome | None:
    """What was decided in the end. None while a Refer still waits for an officer."""
    if override is not None:
        return override.outcome
    return None if decision.proposed is Outcome.REFER else decision.proposed
