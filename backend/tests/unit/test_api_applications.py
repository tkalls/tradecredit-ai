"""POST /applications answers 202 straight away and leaves the work for a worker."""

from fastapi.testclient import TestClient

from app.adapters.memory import InMemoryJobQueue, InMemoryUnitOfWork
from app.api.applications import create_app
from app.main import app


def test_post_returns_202_with_both_ids() -> None:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()
    client = TestClient(create_app(uow, queue))

    response = client.post("/applications")

    assert response.status_code == 202, "202 Accepted: saved, not processed yet"
    body = response.json()
    assert queue.jobs == [(body["job_id"], body["application_id"])], "the ids sent back are real"


def test_the_wired_app_answers() -> None:
    response = TestClient(app).post("/applications")

    assert response.status_code == 202, "app.main wires real adapters into the API"
