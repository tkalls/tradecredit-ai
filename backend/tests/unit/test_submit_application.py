"""submit_application: save the new application first, then queue a job for it."""

import pytest

from app.adapters.memory import InMemoryJobQueue, InMemoryUnitOfWork
from app.domain.application import ApplicationState
from app.services.applications import submit_application


def test_the_application_is_saved_as_received() -> None:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()

    submitted = submit_application(uow, queue)

    with uow:
        stored = uow.applications.get(submitted.application_id)
    assert stored.state is ApplicationState.RECEIVED, "a new application starts in RECEIVED"


def test_one_job_is_queued_for_that_application() -> None:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()

    submitted = submit_application(uow, queue)

    assert queue.jobs == [(submitted.job_id, submitted.application_id)], "exactly one job, for it"


def test_every_submission_gets_its_own_ids() -> None:
    uow, queue = InMemoryUnitOfWork(), InMemoryJobQueue()

    first = submit_application(uow, queue)
    second = submit_application(uow, queue)

    assert first.application_id != second.application_id, "two uploads, two applications"
    assert first.job_id != second.job_id, "two applications, two jobs"


class BrokenQueue:
    def enqueue(self, application_id: str) -> str:
        raise ConnectionError("queue is down")


def test_a_queue_failure_still_leaves_the_application_saved() -> None:
    uow = InMemoryUnitOfWork()

    with pytest.raises(ConnectionError):
        submit_application(uow, BrokenQueue())

    with uow:
        (stored,) = uow.applications._items.values()
    assert stored.state is ApplicationState.RECEIVED, "saved first, so the sweeper can re-queue it"
