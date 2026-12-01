import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.application import Application
from app.domain.documents import StoredFile, check_files
from app.domain.ports import FileStorage, JobQueue, UnitOfWork


@dataclass(frozen=True)
class Submitted:
    application_id: str
    job_id: str


def submit_application(
    uow: UnitOfWork, queue: JobQueue, storage: FileStorage, files: Sequence[StoredFile]
) -> Submitted:
    """Check every file, store them, save the application, then queue its job, in that order."""
    check_files(files)
    application = Application(id=f"app-{uuid.uuid4()}")
    # shortcut: if the save below fails, these files are orphans with no application; harmless
    # until storage costs matter, then add a cleanup job that deletes folders with no application.
    for file in files:
        storage.put(application.id, file)
    with uow:
        uow.applications.add(application)
        uow.commit()
    job_id = queue.enqueue(application.id)
    return Submitted(application_id=application.id, job_id=job_id)


def get_application(uow: UnitOfWork, application_id: str) -> Application:
    """Load one application with its history. Raises ApplicationNotFound."""
    with uow:
        return uow.applications.get(application_id)
