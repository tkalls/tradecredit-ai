import uuid
from dataclasses import dataclass

from app.domain.application import Application
from app.domain.ports import JobQueue, UnitOfWork


@dataclass(frozen=True)
class Submitted:
    application_id: str
    job_id: str


def submit_application(uow: UnitOfWork, queue: JobQueue) -> Submitted:
    application = Application(id=f"app-{uuid.uuid4()}")
    with uow:
        uow.applications.add(application)
        uow.commit()
    job_id = queue.enqueue(application.id)
    return Submitted(application_id=application.id, job_id=job_id)
