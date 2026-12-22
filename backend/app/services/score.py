"""The scoring stage: plain rules over the facts, once an officer's corrections are on top."""

from collections.abc import Callable
from datetime import date

from app.domain.application import ApplicationState
from app.domain.errors import PermanentError
from app.domain.facts import BadCorrection, facts_from
from app.domain.ports import ExtractionStore, ScoreStore, UnitOfWork
from app.domain.scorecard import ReferenceData, score
from app.services.pipeline import Step


def score_step(
    extractions: ExtractionStore,
    uow: UnitOfWork,
    reference: ReferenceData,
    scores: ScoreStore,
    today: Callable[[], date],
) -> Step:
    """SCORING: score the corrected facts as of today, keep the result, go to DECIDING."""

    def run(application_id: str) -> ApplicationState:
        with uow:
            corrections = uow.reviews.corrections(application_id)
        try:
            facts = facts_from(extractions.get(application_id).result, corrections)
        except BadCorrection as error:
            raise PermanentError(str(error)) from error
        scores.put(score(application_id, facts, reference, today()))
        return ApplicationState.DECIDING

    return run
