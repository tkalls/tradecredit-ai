import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse, Response

from app.api.dependencies import Dependencies
from app.api.officer import Officer
from app.api.schemas import (
    ApplicationDetail,
    ApplicationList,
    DecisionIn,
    ExtractionReviewIn,
    OverrideOut,
    SubmitResponse,
)
from app.api.views import application_detail, application_list
from app.domain.documents import (
    MAX_FILE_BYTES,
    BadFileCount,
    BadFileName,
    FileTooLarge,
    StoredFile,
)
from app.domain.facts import BadCorrection
from app.domain.ports import (
    AlreadyOverridden,
    ApplicationNotFound,
    PageNotFound,
    StaleApplication,
)
from app.services.applications import submit_application
from app.services.review import Action, Answer, NotWaiting, decide_refer, settle_fields

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]

# Short, and only in the officer's own browser: it's a picture of a borrower's document.
PAGE_CACHE = "private, max-age=300"
CHANGED = "someone changed this application since you opened it"
# What a refused request gets, whichever endpoint it was. None: the error's own words.
REFUSALS: dict[type[Exception], tuple[int, str | None]] = {
    ApplicationNotFound: (status.HTTP_404_NOT_FOUND, "no such application"),
    StaleApplication: (status.HTTP_409_CONFLICT, CHANGED),
    AlreadyOverridden: (status.HTTP_409_CONFLICT, CHANGED),
    NotWaiting: (status.HTTP_409_CONFLICT, "this application isn't waiting for that"),
    BadCorrection: (status.HTTP_422_UNPROCESSABLE_CONTENT, None),
}


def create_app(deps: Dependencies, lifespan: Lifespan | None = None) -> FastAPI:
    api = FastAPI(title="TradeCredit AI", lifespan=lifespan)
    for error in REFUSALS:
        api.add_exception_handler(error, _refuse)

    @api.post("/applications", status_code=status.HTTP_202_ACCEPTED)
    def post_application(files: list[UploadFile]) -> SubmitResponse:
        # One byte past the limit is enough for check_file to refuse it, and caps memory per file.
        stored = [
            StoredFile(name=file.filename or "", data=file.file.read(MAX_FILE_BYTES + 1))
            for file in files
        ]
        try:
            submitted = submit_application(deps.uow, deps.queue, deps.storage, stored)
        except (BadFileCount, BadFileName, FileTooLarge) as error:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
        return SubmitResponse(application_id=submitted.application_id, job_id=submitted.job_id)

    @api.get("/applications")
    def read_applications() -> ApplicationList:
        return application_list(deps)

    @api.get("/applications/{application_id}")
    def read_application(application_id: str) -> ApplicationDetail:
        return application_detail(deps, application_id)

    @api.get("/applications/{application_id}/documents/{name}/pages/{page}")
    def read_page(application_id: str, name: str, page: str) -> Response:
        # page is text, so "abc" and a number too long to read are pages that don't exist: 404.
        number = int(page) if re.fullmatch(r"[0-9]{1,6}", page) else 0
        try:
            png = deps.pages.image(deps.storage.get(application_id, name), number)
        except (BadFileName, FileNotFoundError, PageNotFound) as error:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such page") from error
        return Response(png, media_type="image/png", headers={"Cache-Control": PAGE_CACHE})

    @api.post(
        "/applications/{application_id}/extraction-review", status_code=status.HTTP_202_ACCEPTED
    )
    def post_extraction_review(
        application_id: str, review: ExtractionReviewIn, officer: Officer
    ) -> SubmitResponse:
        action = Action(application_id, review.version, officer, review.reason, datetime.now(UTC))
        answers = [Answer(given.field, given.value, given.currency) for given in review.corrections]
        job_id = settle_fields(deps.uow, deps.queue, deps.extractions, action, answers)
        return SubmitResponse(application_id=application_id, job_id=job_id)

    @api.post("/applications/{application_id}/decision")
    def post_decision(application_id: str, call: DecisionIn, officer: Officer) -> OverrideOut:
        action = Action(application_id, call.version, officer, call.reason, datetime.now(UTC))
        override = decide_refer(deps.uow, action, call.outcome)
        return OverrideOut.model_validate(override, from_attributes=True)

    return api


def _refuse(request: Request, error: Exception) -> JSONResponse:
    code, words = REFUSALS[type(error)]
    return JSONResponse({"detail": words or str(error)}, code)
