from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI, status
from pydantic import BaseModel

from app.domain.ports import JobQueue, UnitOfWork
from app.services.applications import submit_application


class SubmitResponse(BaseModel):
    application_id: str
    job_id: str


Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_app(uow: UnitOfWork, queue: JobQueue, lifespan: Lifespan | None = None) -> FastAPI:
    # shortcut: one uow shared by every request is fine in memory; Postgres needs one per request
    api = FastAPI(title="TradeCredit AI", lifespan=lifespan)

    @api.post("/applications", status_code=status.HTTP_202_ACCEPTED)
    def post_application() -> SubmitResponse:
        submitted = submit_application(uow, queue)
        return SubmitResponse(application_id=submitted.application_id, job_id=submitted.job_id)

    return api
