"""Contract tests for JobQueue, then what only a queue that outlives its workers can promise."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import Engine, text

from app.adapters.memory import InMemoryJobQueue
from app.adapters.postgres.jobs import PostgresJobQueue
from app.domain.ports import Job, JobQueue


@pytest.fixture(params=["memory", "postgres"])
def queue(request: pytest.FixtureRequest) -> JobQueue:
    if request.param == "memory":
        return InMemoryJobQueue()
    return PostgresJobQueue(request.getfixturevalue("engine"))


def test_the_oldest_job_comes_first_and_each_job_once(queue: JobQueue) -> None:
    first, second = queue.enqueue("app-1"), queue.enqueue("app-2")

    taken = [queue.take(), queue.take(), queue.take()]

    assert taken == [Job(first, "app-1"), Job(second, "app-2"), None], "then the rail is empty"


def test_a_finished_job_leaves_the_others_alone(queue: JobQueue) -> None:
    queue.enqueue("app-1")
    second = queue.enqueue("app-2")
    job = queue.take()
    assert job is not None

    queue.done(job)
    queue.done(job)

    assert queue.take() == Job(second, "app-2"), "done twice is harmless, and the next job waits"


def leases_run_out(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET leased_until = now()"))


def test_a_job_whose_lease_ran_out_is_taken_again(engine: Engine) -> None:
    queue = PostgresJobQueue(engine)
    id = queue.enqueue("app-1")

    assert queue.take() == Job(id, "app-1", attempt=1)
    assert queue.take() is None, "leased, so nobody else gets it"
    leases_run_out(engine)
    assert queue.take() == Job(id, "app-1", attempt=2), "its worker died, so it comes back"


def test_the_lease_lasts_as_long_as_it_says(engine: Engine) -> None:
    queue = PostgresJobQueue(engine, lease=timedelta(minutes=15))
    queue.enqueue("app-1")

    queue.take()

    with engine.connect() as connection:
        left = connection.execute(text("SELECT leased_until - now() FROM jobs")).scalar_one()
    assert timedelta(minutes=14) < left <= timedelta(minutes=15)


def test_a_slow_worker_cannot_finish_a_job_that_someone_else_has_now(engine: Engine) -> None:
    queue = PostgresJobQueue(engine)
    queue.enqueue("app-1")
    slow = queue.take()
    assert slow is not None
    leases_run_out(engine)
    assert queue.take() is not None, "a second worker has it"

    queue.done(slow)

    leases_run_out(engine)
    third = queue.take()
    assert third is not None and third.attempt == 3, "still on the rail if the second one dies too"


def test_workers_taking_at_the_same_time_never_get_the_same_job(engine: Engine) -> None:
    queue = PostgresJobQueue(engine)
    queued = [queue.enqueue(f"app-{number}") for number in range(60)]
    taken: list[str] = []
    start = threading.Barrier(6)

    def work() -> None:
        start.wait()
        while (job := queue.take()) is not None:
            taken.append(job.id)

    workers = [threading.Thread(target=work) for _ in range(6)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)

    assert sorted(taken) == sorted(queued), "every job once"


def test_a_job_another_worker_is_just_taking_is_skipped_not_waited_for(engine: Engine) -> None:
    queue = PostgresJobQueue(engine)
    first, second = queue.enqueue("app-1"), queue.enqueue("app-2")

    with ThreadPoolExecutor() as pool, engine.connect() as other:
        other.execute(text("SELECT id FROM jobs WHERE id = :id FOR UPDATE"), {"id": first})
        job = pool.submit(queue.take).result(timeout=10)

    assert job == Job(second, "app-2")
