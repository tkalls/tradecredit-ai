"""The line cook: take a ticket off the rail, cook it with run_job, take the next one."""

import logging
import threading
from collections.abc import Mapping

from app.domain.application import ApplicationState
from app.domain.ports import JobQueue, UnitOfWork
from app.services.pipeline import RetryPolicy, Step, run_job

log = logging.getLogger(__name__)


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
        """Take one job and run it. False if the rail was empty."""
        job = self._queue.take()
        if job is None:
            return False
        try:
            run_job(job, self._uow, self._steps, self._policy)
        except Exception:
            # One bad ticket must not take the cook off the line. The application stays put.
            log.exception("job_crashed job=%s app=%s", job.id, job.application_id)
        return True

    def run(self) -> None:
        while not self._stopping.is_set():
            if not self.run_once():
                self._stopping.wait(self._idle_seconds)

    def stop(self) -> None:
        """Finish the current job, then leave the loop."""
        self._stopping.set()
