"""What the endpoints need from outside. main.py passes the real ones, tests pass in-memory ones."""

from dataclasses import dataclass

from app.domain.policy import Policy
from app.domain.ports import (
    DecisionStore,
    ExtractionStore,
    FileStorage,
    JobQueue,
    PageRenderer,
    ParsedStore,
    ScoreStore,
    UnitOfWork,
)


@dataclass(frozen=True, slots=True)
class Dependencies:
    # shortcut: one uow shared by every request is fine in memory; Postgres needs one per request
    uow: UnitOfWork
    queue: JobQueue
    storage: FileStorage
    parsed: ParsedStore
    extractions: ExtractionStore
    scores: ScoreStore
    decisions: DecisionStore
    pages: PageRenderer
    policy: Policy
