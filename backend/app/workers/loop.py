"""The line cook: take a ticket off the rail, cook it with run_job, take the next one.

Nothing stays in a working state with nobody working on it. A worker that dies says nothing, so
its job comes back when the lease runs out, and after MAX_ATTEMPTS of those the application goes
to FAILED for a person to look at.
"""

import logging
import threading
from collections.abc import Mapping

from app.domain.application import ALLOWED_TRANSITIONS, ApplicationState
from app.domain.ports import ApplicationNotFound, Job, JobQueue, UnitOfWork
from app.services.pipeline import ACTOR, RetryPolicy, Step, run_job

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3


class Worker(threading.Thread):
    def __init__(
        self,
        queue: JobQueue,
        uow: UnitOfWork,
        steps: Mapping[ApplicationState, Step],
        policy: RetryPolicy,
        *,
        idle_seconds: float = 0.5,
    ) -> None:
        super().__init__(name="worker", daemon=True)
        self._queue = queue
        self._uow = uow
        self._steps = steps
        self._policy = policy
        self._idle_seconds = idle_seconds
        self._stopping = threading.Event()

    def run_once(self) -> bool:
        """Take one job and run it. False if the rail was empty.

        Raises only when the application or the queue can't be reached. The job isn't done then,
        so it comes back when its lease runs out.
        """
        job = self._queue.take()
        if job is None:
            return False
        if job.attempt > MAX_ATTEMPTS:
            self._give_up(job, f"{MAX_ATTEMPTS} workers stopped while working on it")
        else:
            try:
                run_job(job, self._uow, self._steps, self._policy)
            except Exception as error:
                # One bad ticket must not take the cook off the line.
                log.exception("job_crashed job=%s app=%s", job.id, job.application_id)
                self._give_up(job, str(error) or type(error).__name__)
        self._queue.done(job)
        return True

    def _give_up(self, job: Job, why: str) -> None:
        """Move the application to FAILED, unless it's finished or waiting for a person."""
        try:
            with self._uow:
                application = self._uow.applications.get(job.application_id)
                if ApplicationState.FAILED in ALLOWED_TRANSITIONS[application.state]:
                    reason = f"job {job.id}: {why}"
                    application.move_to(ApplicationState.FAILED, actor=ACTOR, reason=reason)
                    self._uow.applications.save(application)
                    self._uow.commit()
        except ApplicationNotFound:
            log.error("job_for_nothing job=%s app=%s", job.id, job.application_id)

    def run(self) -> None:
        while not self._stopping.is_set():
            try:
                worked = self.run_once()
            except Exception:
                log.exception("worker_error")
                worked = False
            if not worked:
                self._stopping.wait(self._idle_seconds)

    def stop(self) -> None:
        """Finish the current job, then leave the loop."""
        self._stopping.set()
