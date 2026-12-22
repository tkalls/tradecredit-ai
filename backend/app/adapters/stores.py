"""Every store the app needs, all in memory or all in Postgres, depending on the settings."""

from dataclasses import dataclass

from app.adapters.memory import (
    InMemoryDecisionStore,
    InMemoryExtractionStore,
    InMemoryFileStorage,
    InMemoryJobQueue,
    InMemoryParsedStore,
    InMemoryScoreStore,
    InMemoryUnitOfWork,
)
from app.adapters.postgres import tables
from app.adapters.postgres.engine import open_engine
from app.adapters.postgres.jobs import PostgresJobQueue
from app.adapters.postgres.records import (
    PostgresFileStorage,
    PostgresParsedStore,
    PostgresRecordStore,
)
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.config import Settings
from app.domain.decision import Decision
from app.domain.ports import (
    DecisionStore,
    ExtractionRecord,
    ExtractionStore,
    FileStorage,
    JobQueue,
    ParsedStore,
    ScoreStore,
    UnitOfWork,
)
from app.domain.score import ScoreResult


@dataclass(frozen=True, slots=True)
class Stores:
    uow: UnitOfWork
    queue: JobQueue
    storage: FileStorage
    parsed: ParsedStore
    extractions: ExtractionStore
    scores: ScoreStore
    decisions: DecisionStore


def open_stores(settings: Settings) -> Stores:
    """Postgres if TC_DATABASE_URL is set, else in memory, where a restart loses everything."""
    if not settings.database_url:
        return Stores(
            uow=InMemoryUnitOfWork(),
            queue=InMemoryJobQueue(),
            storage=InMemoryFileStorage(),
            parsed=InMemoryParsedStore(),
            extractions=InMemoryExtractionStore(),
            scores=InMemoryScoreStore(),
            decisions=InMemoryDecisionStore(),
        )
    engine = open_engine(settings.database_url)
    return Stores(
        uow=PostgresUnitOfWork(engine),
        queue=PostgresJobQueue(engine),
        storage=PostgresFileStorage(engine),
        parsed=PostgresParsedStore(engine),
        extractions=PostgresRecordStore(engine, tables.extractions, ExtractionRecord),
        scores=PostgresRecordStore(engine, tables.scores, ScoreResult),
        decisions=PostgresRecordStore(engine, tables.decisions, Decision),
    )
