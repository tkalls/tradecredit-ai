"""The scoring stage: the extraction, plus what an officer corrected, scored as of today."""

import random
from datetime import UTC, date, datetime
from decimal import Decimal

from app.adapters.fake_llm import FAKE_USAGE
from app.adapters.memory import InMemoryExtractionStore, InMemoryScoreStore, InMemoryUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.decision import Correction
from app.domain.ports import ExtractionRecord, Job
from app.domain.score import Outcome
from app.domain.scorecard import ReferenceData
from app.services.pipeline import RetryPolicy, run_job
from app.services.score import score_step
from tests.unit.test_extract_stage import APPLICATION

S = ApplicationState
TODAY = date(2026, 12, 22)
REFERENCE = ReferenceData(frozenset({"Qzarvia-9"}), {"USD": Decimal(1), "TZS": Decimal(2500)})


def corrected(field: str, value: str, currency: str | None = None) -> Correction:
    at = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
    return Correction(field, value, currency, actor="officer-1", reason="read the page", at=at)


def cook(*corrections: Correction) -> tuple[Application, InMemoryScoreStore, list[float]]:
    """Run the worker on an application that is waiting to be scored."""
    uow, extractions, scores = InMemoryUnitOfWork(), InMemoryExtractionStore(), InMemoryScoreStore()
    with uow:
        uow.applications.add(Application("app-1", S.SCORING))
        uow.reviews.add_corrections("app-1", corrections)
        uow.commit()
    extractions.put(ExtractionRecord("app-1", APPLICATION, (), FAKE_USAGE, "test"))
    steps = {S.SCORING: score_step(extractions, uow, REFERENCE, scores, lambda: TODAY)}
    waits: list[float] = []

    rng = random.Random(7)  # noqa: S311
    run_job(Job("job-1", "app-1"), uow, steps, RetryPolicy(), sleep=waits.append, rng=rng)

    with uow:
        return uow.applications.get("app-1"), scores, waits


def test_a_scored_application_goes_to_deciding_with_its_score_kept() -> None:
    application, scores, _ = cook()

    result = scores.get("app-1")
    assert application.state is S.DECIDING
    assert (result.application_id, result.scored_on) == ("app-1", TODAY)
    assert result.missing == ("monthly_inflows",), "this pack has two months of statements"


def test_the_officers_correction_is_what_gets_scored() -> None:
    _, before, _ = cook()
    _, after, _ = cook(corrected("supplier_country", "Qzarvia-9"))

    assert before.get("app-1").outcome is Outcome.REFER
    assert after.get("app-1").outcome is Outcome.DECLINE


def test_a_correction_nobody_can_read_fails_without_retrying() -> None:
    application, _, waits = cook(corrected("shoe_size", "42"))

    assert application.state is S.FAILED
    assert "shoe_size: no such field" in application.history[-1].reason
    assert waits == [], "the same bad correction would fail the same way every time"
