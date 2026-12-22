"""What the endpoints need from outside. main.py passes the real ones, tests pass in-memory ones."""

from dataclasses import dataclass

from app.domain.ports import ExtractionStore, FileStorage, JobQueue, UnitOfWork


@dataclass(frozen=True, slots=True)
class Dependencies:
    # shortcut: one uow shared by every request is fine in memory; Postgres needs one per request
    uow: UnitOfWork
    queue: JobQueue
    storage: FileStorage
    extractions: ExtractionStore
