"""POST /applications stores the files and answers 202; GET /applications/{id} shows the state."""

from fastapi.testclient import TestClient

from app.adapters.memory import InMemoryFileStorage, InMemoryJobQueue, InMemoryUnitOfWork
from app.api.applications import create_app
from app.domain.application import Application, ApplicationState
from app.domain.documents import MAX_FILE_BYTES
from app.main import app

ONE_FILE = [("files", ("invoice.pdf", b"%PDF-1.7 synthetic", "application/pdf"))]


class NamesAtEnqueue(InMemoryJobQueue):
    """A queue that writes down which files were in the fridge when each ticket went up."""

    def __init__(self, storage: InMemoryFileStorage) -> None:
        super().__init__()
        self.storage = storage
        self.seen: list[str] = []

    def enqueue(self, application_id: str) -> str:
        self.seen = self.storage.names(application_id)
        return super().enqueue(application_id)


def kitchen() -> tuple[InMemoryUnitOfWork, InMemoryJobQueue, InMemoryFileStorage, TestClient]:
    uow, queue, storage = InMemoryUnitOfWork(), InMemoryJobQueue(), InMemoryFileStorage()
    return uow, queue, storage, TestClient(create_app(uow, queue, storage))


def test_post_with_files_stores_them_before_queueing() -> None:
    uow, storage = InMemoryUnitOfWork(), InMemoryFileStorage()
    queue = NamesAtEnqueue(storage)
    client = TestClient(create_app(uow, queue, storage))
    files = ONE_FILE + [("files", ("notes.txt", b"synthetic", "text/plain"))]

    response = client.post("/applications", files=files)

    assert response.status_code == 202, "202 Accepted: saved, not processed yet"
    body = response.json()
    assert queue.jobs == [(body["job_id"], body["application_id"])], "the ids sent back are real"
    assert queue.seen == ["invoice.pdf", "notes.txt"], "both files were stored before the ticket"


def test_a_bad_file_name_stores_nothing_and_answers_422() -> None:
    uow, queue, storage, client = kitchen()
    files = ONE_FILE + [("files", ("../escape.pdf", b"synthetic", "application/pdf"))]

    response = client.post("/applications", files=files)

    assert response.status_code == 422, "one bad name refuses the whole upload"
    assert storage._files == {}, "not even the good file was stored"
    assert uow.applications._items == {}, "no application saved"
    assert queue.jobs == [], "no job queued"


def test_a_file_over_the_limit_answers_422() -> None:
    _, queue, _, client = kitchen()
    big = [("files", ("big.pdf", b"x" * (MAX_FILE_BYTES + 1), "application/pdf"))]

    response = client.post("/applications", files=big)

    assert response.status_code == 422, "over 20 MB is refused"
    assert queue.jobs == [], "no job queued"


def test_post_with_no_files_answers_422() -> None:
    _, queue, _, client = kitchen()

    response = client.post("/applications")

    assert response.status_code == 422, "an application needs at least one file"
    assert queue.jobs == [], "no job queued"


def test_eleven_files_answer_422() -> None:
    _, queue, _, client = kitchen()
    files = [("files", (f"doc{i}.txt", b"synthetic", "text/plain")) for i in range(11)]

    response = client.post("/applications", files=files)

    assert response.status_code == 422, "10 files at most"
    assert queue.jobs == [], "no job queued"


def test_get_shows_the_state_and_its_history() -> None:
    uow, _, _, client = kitchen()
    application = Application(id="app-1")
    application.move_to(ApplicationState.PARSING, actor="worker", reason="job job-1")
    with uow:
        uow.applications.add(application)
        uow.commit()

    response = client.get("/applications/app-1")

    assert response.status_code == 200, "a known id answers"
    body = response.json()
    assert body["id"] == "app-1", "the application asked for"
    assert body["state"] == "PARSING", "its current state"
    (entry,) = body["history"]
    assert {k: entry[k] for k in ("from", "to", "actor", "reason")} == {
        "from": "RECEIVED",
        "to": "PARSING",
        "actor": "worker",
        "reason": "job job-1",
    }, "each audit line is sent with 'from' as the key"
    assert entry["at"], "and when it happened"


def test_get_unknown_id_is_404() -> None:
    *_, client = kitchen()

    response = client.get("/applications/app-missing")

    assert response.status_code == 404, "no such application"


def test_the_wired_app_answers() -> None:
    response = TestClient(app).post("/applications", files=ONE_FILE)

    assert response.status_code == 202, "app.main wires real adapters into the API"
