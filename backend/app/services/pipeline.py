"""run_job: a worker takes one ticket and cooks its application one stage at a time.

The steps table decides the menu: each working state maps to the function that does its work,
and a state with no step is where the cook stops. Retries stay inside a stage (design section 6:
a retry is not a move). Only success, a PermanentError, or running out of attempts moves the
application, and every move goes through move_to(), then save(), then commit().
"""

import logging
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from app.domain.application import Application, ApplicationState
from app.domain.errors import PermanentError
from app.domain.ports import (
    DocumentParser,
    FileStorage,
    Job,
    ParsedStore,
    StaleApplication,
    UnitOfWork,
)

log = logging.getLogger(__name__)

ACTOR = "worker"


@dataclass(frozen=True, slots=True)
class Route:
    """Where a step sends the application, with a reason for the audit log beyond the job id."""

    to: ApplicationState
    why: str


# A step does one stage of work for this application id and returns where to go next.
Step = Callable[[str], ApplicationState | Route]


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_seconds: float = 1.0
    cap_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("a stage needs at least one attempt")

    def delay(self, attempt: int, rng: random.Random) -> float:
        """Full jitter: a random wait between 0 and the capped exponential."""
        return rng.uniform(0, min(self.cap_seconds, self.base_seconds * 2**attempt))


@dataclass(frozen=True)
class StageTiming:
    state: ApplicationState
    attempts: int
    wall_ms: float
    cpu_ms: float


@dataclass(frozen=True)
class JobReport:
    application_id: str
    final_state: ApplicationState
    stages: tuple[StageTiming, ...]


@dataclass(frozen=True)
class _StageResult:
    next_state: ApplicationState
    why: str  # the step's own reason, or "" when the job id says it all
    error: Exception | None  # set when the stage failed, then next_state is FAILED
    timing: StageTiming


def run_job(
    job: Job,
    uow: UnitOfWork,
    steps: Mapping[ApplicationState, Step],
    policy: RetryPolicy,
    *,
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
) -> JobReport:
    """Take the application from RECEIVED through every stage that has a step, then report."""
    rng = rng if rng is not None else random.Random()  # noqa: S311 (jitter, not security)
    stages: list[StageTiming] = []
    try:
        application = _load(uow, job.application_id)
        if application.state is ApplicationState.RECEIVED:
            _move(uow, application, ApplicationState.PARSING, f"job {job.id}")

        while (step := steps.get(application.state)) is not None:
            application = _load(uow, job.application_id)  # fresh, so a second cook shows up on save
            result = _cook_stage(step, application, policy, sleep, rng)
            stages.append(result.timing)
            _log_stage(application.id, result.timing)
            reason = (
                _success(job, result.why) if result.error is None else _failure(job, result.error)
            )
            _move(uow, application, result.next_state, reason)
    except StaleApplication:
        log.warning("job_stale job=%s app=%s: another worker saved first", job.id, application.id)
        application = _load(uow, job.application_id)

    return JobReport(job.application_id, application.state, tuple(stages))


def parse_step(storage: FileStorage, parser: DocumentParser, parsed: ParsedStore) -> Step:
    """PARSING: read every stored file into text, keep it, go to EXTRACTING."""

    def parse(application_id: str) -> ApplicationState:
        names = storage.names(application_id)
        if not names:
            raise PermanentError("no documents")
        documents = [parser.parse(storage.get(application_id, name)) for name in names]
        parsed.put(application_id, documents)
        return ApplicationState.EXTRACTING

    return parse


def _cook_stage(
    step: Step,
    application: Application,
    policy: RetryPolicy,
    sleep: Callable[[float], None],
    rng: random.Random,
) -> _StageResult:
    """Run one stage's step, retrying ordinary errors, timing every attempt."""
    wall = cpu = 0.0
    answer: ApplicationState | Route = ApplicationState.FAILED
    error: Exception | None = None
    for attempt in range(policy.max_attempts):
        if attempt > 0:
            sleep(policy.delay(attempt - 1, rng))
        wall_start, cpu_start = time.perf_counter(), time.process_time()
        try:
            answer, error = step(application.id), None
        except Exception as caught:
            answer, error = ApplicationState.FAILED, caught
        wall += time.perf_counter() - wall_start
        cpu += time.process_time() - cpu_start
        if error is None or isinstance(error, PermanentError):
            break

    timing = StageTiming(application.state, attempt + 1, wall * 1000, cpu * 1000)
    route = answer if isinstance(answer, Route) else Route(answer, "")
    return _StageResult(route.to, route.why, error, timing)


def _load(uow: UnitOfWork, application_id: str) -> Application:
    with uow:
        return uow.applications.get(application_id)


def _move(uow: UnitOfWork, application: Application, to: ApplicationState, reason: str) -> None:
    with uow:
        application.move_to(to, actor=ACTOR, reason=reason)
        uow.applications.save(application)
        uow.commit()


def _success(job: Job, why: str) -> str:
    return f"job {job.id}: {why}" if why else f"job {job.id}"


def _failure(job: Job, error: Exception) -> str:
    # str() of some errors is empty, and move_to() refuses an empty reason.
    return f"job {job.id}: {str(error) or type(error).__name__}"


def _log_stage(application_id: str, timing: StageTiming) -> None:
    log.info(
        "stage_done app=%s state=%s attempts=%d wall_ms=%.1f cpu_ms=%.1f",
        application_id,
        timing.state,
        timing.attempts,
        timing.wall_ms,
        timing.cpu_ms,
    )
