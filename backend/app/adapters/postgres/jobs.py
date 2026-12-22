"""The job queue as a table (ADR-0002): SKIP LOCKED shares it out, a lease brings a job back."""

import uuid
from datetime import timedelta

from sqlalchemy import Engine, delete, func, insert, or_, select, update

from app.adapters.postgres.tables import jobs
from app.domain.ports import Job

# shortcut: one long lease, so a dead worker's job waits up to this long. It has to outlast three
# slow extractions on a local model (3 minutes each); renew it from the worker to make it short.
LEASE = timedelta(minutes=15)


class PostgresJobQueue:
    def __init__(self, engine: Engine, lease: timedelta = LEASE) -> None:
        self._engine = engine
        self._lease = lease

    def enqueue(self, application_id: str) -> str:
        job_id = f"job-{uuid.uuid4()}"
        with self._engine.begin() as connection:
            connection.execute(insert(jobs).values(id=job_id, application_id=application_id))
        return job_id

    def take(self) -> Job | None:
        # The database's clock everywhere, so workers with different clocks agree on a lease.
        free = or_(jobs.c.leased_until.is_(None), jobs.c.leased_until <= func.now())
        oldest = (
            select(jobs.c.id)
            .where(free)
            .order_by(jobs.c.number)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        lease = (
            update(jobs)
            .where(jobs.c.id == oldest.scalar_subquery())
            .values(attempts=jobs.c.attempts + 1, leased_until=func.now() + self._lease)
            .returning(jobs.c.id, jobs.c.application_id, jobs.c.attempts)
        )
        with self._engine.begin() as connection:
            row = connection.execute(lease).first()
        return Job(row.id, row.application_id, row.attempts) if row else None

    def done(self, job: Job) -> None:
        # The attempt number says whether the lease is still this worker's.
        mine = delete(jobs).where(jobs.c.id == job.id, jobs.c.attempts == job.attempt)
        with self._engine.begin() as connection:
            connection.execute(mine)
