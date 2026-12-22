import copy
import threading
import uuid
from collections.abc import Sequence
from typing import Self

from app.domain.application import Application
from app.domain.decision import Correction, Decision, Override
from app.domain.documents import ParsedDocument, StoredFile, check_file, check_file_name
from app.domain.ports import (
    AlreadyOverridden,
    ApplicationAlreadyExists,
    ApplicationNotFound,
    ExtractionRecord,
    Job,
    StaleApplication,
)
from app.domain.score import ScoreResult


class InMemoryApplicationRepository:
    def __init__(self) -> None:
        self._items: dict[str, Application] = {}

    def add(self, application: Application) -> None:
        if application.id in self._items:
            raise ApplicationAlreadyExists(application.id)
        self._items[application.id] = copy.deepcopy(application)

    def get(self, id: str) -> Application:
        if id not in self._items:
            raise ApplicationNotFound(id)
        return copy.deepcopy(self._items[id])

    def save(self, application: Application) -> None:
        stored = self._items.get(application.id)
        if stored is None:
            raise ApplicationNotFound(application.id)
        if stored.version != application.version:
            raise StaleApplication(application.id)
        if application.history[: len(stored.history)] != stored.history:
            raise ValueError(f"{application.id}: a save can only add to the audit log")
        application.version += 1
        self._items[application.id] = copy.deepcopy(application)

    def list_recent(self, limit: int) -> list[Application]:
        return [copy.deepcopy(item) for item in list(self._items.values())[::-1][:limit]]


class InMemoryReviewRepository:
    # Tuples of frozen records, so a shallow copy of each dict is a full snapshot.
    def __init__(self) -> None:
        self._corrections: dict[str, tuple[Correction, ...]] = {}
        self._overrides: dict[str, Override] = {}

    def add_corrections(self, application_id: str, corrections: Sequence[Correction]) -> None:
        self._corrections[application_id] = (*self.corrections(application_id), *corrections)

    def corrections(self, application_id: str) -> tuple[Correction, ...]:
        return self._corrections.get(application_id, ())

    def add_override(self, application_id: str, override: Override) -> None:
        if application_id in self._overrides:
            raise AlreadyOverridden(application_id)
        self._overrides[application_id] = override

    def override(self, application_id: str) -> Override | None:
        return self._overrides.get(application_id)


class InMemoryUnitOfWork:
    def __init__(self) -> None:
        self.applications = InMemoryApplicationRepository()
        self.reviews = InMemoryReviewRepository()
        self.commit()
        # The API threads and the worker thread share one unit of work, so one `with` block at a
        # time: otherwise one block's rollback could throw away another's uncommitted add.
        self._lock = threading.RLock()
        self._inside = False

    def __enter__(self) -> Self:
        self._lock.acquire()
        if self._inside:
            self._lock.release()
            raise RuntimeError("this thread is already inside a unit of work")
        self._inside = True
        return self

    def __exit__(self, *args: object) -> None:
        try:
            self.rollback()
        finally:
            self._inside = False
            self._lock.release()

    def commit(self) -> None:
        self._applications = copy.deepcopy(self.applications._items)
        self._corrections = dict(self.reviews._corrections)
        self._overrides = dict(self.reviews._overrides)

    def rollback(self) -> None:
        self.applications._items = copy.deepcopy(self._applications)
        self.reviews._corrections = dict(self._corrections)
        self.reviews._overrides = dict(self._overrides)


class InMemoryJobQueue:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, str]] = []  # (job_id, application_id), oldest first

    def enqueue(self, application_id: str) -> str:
        job_id = f"job-{uuid.uuid4()}"
        self.jobs.append((job_id, application_id))
        return job_id

    def take(self) -> Job | None:
        try:
            job_id, application_id = self.jobs.pop(0)
        except IndexError:
            return None
        return Job(id=job_id, application_id=application_id)

    def done(self, job: Job) -> None:
        """take() already removed it. No leases: a dead process takes this queue with it."""


class InMemoryFileStorage:
    def __init__(self) -> None:
        self._files: dict[str, dict[str, bytes]] = {}

    def put(self, application_id: str, file: StoredFile) -> None:
        check_file(file)
        self._files.setdefault(application_id, {})[file.name] = file.data

    def names(self, application_id: str) -> list[str]:
        return sorted(self._files.get(application_id, {}))

    def get(self, application_id: str, name: str) -> StoredFile:
        check_file_name(name)
        try:
            return StoredFile(name=name, data=self._files[application_id][name])
        except KeyError:
            raise FileNotFoundError(f"{application_id}/{name}") from None


class InMemoryParsedStore:
    def __init__(self) -> None:
        self._documents: dict[str, list[ParsedDocument]] = {}

    def put(self, application_id: str, documents: list[ParsedDocument]) -> None:
        self._documents[application_id] = list(documents)

    def get(self, application_id: str) -> list[ParsedDocument]:
        return list(self._documents[application_id])


class InMemoryExtractionStore:
    def __init__(self) -> None:
        self._records: dict[str, ExtractionRecord] = {}

    def put(self, record: ExtractionRecord) -> None:
        self._records[record.application_id] = record

    def get(self, application_id: str) -> ExtractionRecord:
        return self._records[application_id]


class InMemoryScoreStore:
    def __init__(self) -> None:
        self._scores: dict[str, ScoreResult] = {}

    def put(self, score: ScoreResult) -> None:
        self._scores[score.application_id] = score

    def get(self, application_id: str) -> ScoreResult:
        return self._scores[application_id]


class InMemoryDecisionStore:
    def __init__(self) -> None:
        self._decisions: dict[str, Decision] = {}

    def put(self, decision: Decision) -> None:
        self._decisions[decision.application_id] = decision

    def get(self, application_id: str) -> Decision:
        return self._decisions[application_id]
