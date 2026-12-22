"""submit_application: check every file, store them, save the application, then queue a job."""

import pytest

from app.adapters.memory import InMemoryFileStorage, InMemoryJobQueue, InMemoryUnitOfWork
from app.domain.application import ApplicationState
from app.domain.documents import MAX_FILES, BadFileCount, StoredFile
from app.domain.ports import Job
from app.services.applications import submit_application

FILES = [StoredFile("invoice.pdf", b"%PDF-1.7 synthetic"), StoredFile("notes.txt", b"synthetic")]


def test_the_application_is_saved_as_received() -> None:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()

    submitted = submit_application(uow, queue, InMemoryFileStorage(), FILES)

    with uow:
        stored = uow.applications.get(submitted.application_id)
    assert stored.state is ApplicationState.RECEIVED, "a new application starts in RECEIVED"


def test_one_job_is_queued_for_that_application() -> None:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()

    submitted = submit_application(uow, queue, InMemoryFileStorage(), FILES)

    assert queue.jobs == [(submitted.job_id, submitted.application_id)], "exactly one job, for it"


def test_every_submission_gets_its_own_ids() -> None:
    uow, queue, storage = InMemoryUnitOfWork(), InMemoryJobQueue(), InMemoryFileStorage()

    first = submit_application(uow, queue, storage, FILES)
    second = submit_application(uow, queue, storage, FILES)

    assert first.application_id != second.application_id, "two uploads, two applications"
    assert first.job_id != second.job_id, "two applications, two jobs"


def test_the_files_are_stored_under_the_new_application() -> None:
    storage = InMemoryFileStorage()

    submitted = submit_application(InMemoryUnitOfWork(), InMemoryJobQueue(), storage, FILES)

    assert storage.names(submitted.application_id) == ["invoice.pdf", "notes.txt"], "both kept"


@pytest.mark.parametrize("count", [0, MAX_FILES + 1])
def test_a_wrong_number_of_files_is_refused_before_anything_happens(count: int) -> None:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()
    files = [StoredFile(f"doc{index}.txt", b"synthetic") for index in range(count)]

    with pytest.raises(BadFileCount):
        submit_application(uow, queue, InMemoryFileStorage(), files)

    assert uow.applications._items == {}, "no application saved"
    assert queue.jobs == [], "no job queued"


class BrokenQueue:
    def enqueue(self, application_id: str) -> str:
        raise ConnectionError("queue is down")

    def take(self) -> None:
        return None

    def done(self, job: Job) -> None:
        return None


def test_a_queue_failure_still_leaves_the_application_saved() -> None:
    uow = InMemoryUnitOfWork()

    with pytest.raises(ConnectionError):
        submit_application(uow, BrokenQueue(), InMemoryFileStorage(), FILES)

    with uow:
        (stored,) = uow.applications._items.values()
    assert stored.state is ApplicationState.RECEIVED, "saved first, so the sweeper can re-queue it"


def test_take_hands_out_the_oldest_job_and_removes_it() -> None:
    uow, queue, storage = InMemoryUnitOfWork(), InMemoryJobQueue(), InMemoryFileStorage()
    first = submit_application(uow, queue, storage, FILES)
    second = submit_application(uow, queue, storage, FILES)

    taken = [queue.take(), queue.take(), queue.take()]

    assert [(j.id, j.application_id) if j else None for j in taken] == [
        (first.job_id, first.application_id),
        (second.job_id, second.application_id),
        None,
    ], "oldest first, each job once, then None when the rail is empty"
