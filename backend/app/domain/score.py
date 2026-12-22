"""What the scorecard answers with: an outcome, the points behind it, and the facts it read.

The rules themselves live in the scorecard. These shapes refuse an answer that could never be
right, so no rule, retry or model can produce a Fund that a blank fact or a hard stop forbids.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class Outcome(StrEnum):
    FUND = "FUND"
    REFER = "REFER"  # a credit officer decides
    DECLINE = "DECLINE"


@dataclass(frozen=True, slots=True)
class HardStop:
    """A rule that settles the outcome whatever the points say."""

    rule: str  # "sanctioned_supplier_country"
    outcome: Outcome
    clause: str  # the credit policy clause behind it: "2.3"
    reason: str
    fields: tuple[str, ...]  # the facts it read, so a screen can open them on the page

    def __post_init__(self) -> None:
        if self.outcome is Outcome.FUND:
            raise ValueError(f"{self.rule}: a hard stop can't fund")


@dataclass(frozen=True, slots=True)
class Factor:
    """One weighted rule: what it measured and the points that earned."""

    name: str  # "debt_service_coverage"
    value: Decimal | None  # None when a fact it needs is missing
    points: int
    max_points: int
    clause: str
    reason: str
    fields: tuple[str, ...]

    def __post_init__(self) -> None:
        if not 0 <= self.points <= self.max_points:
            raise ValueError(f"{self.name}: {self.points} points, not 0 to {self.max_points}")
        if self.value is None and self.points:
            raise ValueError(f"{self.name}: a missing fact can't earn points")


@dataclass(frozen=True, slots=True)
class ScoreResult:
    application_id: str
    outcome: Outcome
    score: int  # 0 to 100
    hard_stops: tuple[HardStop, ...]
    factors: tuple[Factor, ...]
    missing: tuple[str, ...]  # required facts the pack doesn't state
    version: str  # the scorecard that produced this
    scored_on: date  # ratios like years trading depend on the day, so a replay needs it

    def __post_init__(self) -> None:
        if not 0 <= self.score <= 100:
            raise ValueError(f"score {self.score} is not 0 to 100")
        if self.outcome is Outcome.FUND and (self.hard_stops or self.missing):
            raise ValueError("a hard stop or a missing fact can't end in Fund")
        declined = any(stop.outcome is Outcome.DECLINE for stop in self.hard_stops)
        if declined and self.outcome is not Outcome.DECLINE:
            raise ValueError("a hard stop that declines settles the outcome")
