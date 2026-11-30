import copy
import uuid
from typing import Self

from app.domain.application import Application
from app.domain.documents import StoredFile, check_file, check_file_name
from app.domain.ports import ApplicationAlreadyExists, ApplicationNotFound, StaleApplication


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
        application.version += 1
        self._items[application.id] = copy.deepcopy(application)


class InMemoryUnitOfWork:
    def __init__(self) -> None:
        self.applications = InMemoryApplicationRepository()
        self._snapshot: dict[str, Application] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.rollback()

    def commit(self) -> None:
        self._snapshot = copy.deepcopy(self.applications._items)

    def rollback(self) -> None:
        self.applications._items = copy.deepcopy(self._snapshot)


class InMemoryJobQueue:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, str]] = []  # (job_id, application_id), oldest first

    def enqueue(self, application_id: str) -> str:
        job_id = f"job-{uuid.uuid4()}"
        self.jobs.append((job_id, application_id))
        return job_id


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
