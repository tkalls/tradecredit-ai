from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime

from fastapi import FastAPI, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.domain.documents import (
    MAX_FILE_BYTES,
    BadFileCount,
    BadFileName,
    FileTooLarge,
    StoredFile,
)
from app.domain.ports import ApplicationNotFound, FileStorage, JobQueue, UnitOfWork
from app.services.applications import get_application, submit_application


class SubmitResponse(BaseModel):
    application_id: str
    job_id: str


class TransitionOut(BaseModel):
    from_: str = Field(serialization_alias="from")
    to: str
    actor: str
    reason: str
    at: datetime


class ApplicationOut(BaseModel):
    id: str
    state: str
    history: list[TransitionOut]


Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_app(
    uow: UnitOfWork, queue: JobQueue, storage: FileStorage, lifespan: Lifespan | None = None
) -> FastAPI:
    # shortcut: one uow shared by every request is fine in memory; Postgres needs one per request
    api = FastAPI(title="TradeCredit AI", lifespan=lifespan)

    @api.post("/applications", status_code=status.HTTP_202_ACCEPTED)
    def post_application(files: list[UploadFile]) -> SubmitResponse:
        # One byte past the limit is enough for check_file to refuse it, and caps memory per file.
        stored = [
            StoredFile(name=file.filename or "", data=file.file.read(MAX_FILE_BYTES + 1))
            for file in files
        ]
        try:
            submitted = submit_application(uow, queue, storage, stored)
        except (BadFileCount, BadFileName, FileTooLarge) as error:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
        return SubmitResponse(application_id=submitted.application_id, job_id=submitted.job_id)

    @api.get("/applications/{application_id}")
    def read_application(application_id: str) -> ApplicationOut:
        try:
            application = get_application(uow, application_id)
        except ApplicationNotFound as error:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such application") from error
        history = [
            TransitionOut(
                from_=entry.from_state,
                to=entry.to_state,
                actor=entry.actor,
                reason=entry.reason,
                at=entry.at,
            )
            for entry in application.history
        ]
        return ApplicationOut(id=application.id, state=application.state, history=history)

    return api
