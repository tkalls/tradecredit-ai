"""The JSON the API speaks. docs/design.md section 7 says what each endpoint means.

Amounts are strings: a JSON number would lose cents.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.domain.application import ApplicationState
from app.domain.evidence import Verdict
from app.domain.score import Outcome


class SubmitResponse(BaseModel):
    application_id: str
    job_id: str


class MoneyOut(BaseModel):
    amount: str
    currency: str


class ApplicationSummary(BaseModel):
    """One row of the queue. The nulls fill in as the pipeline gets that far."""

    id: str
    state: ApplicationState
    applicant_name: str | None
    requested: MoneyOut | None
    outcome: Outcome | None  # final if decided, else what the scorecard proposed
    updated_at: datetime | None


class ApplicationList(BaseModel):
    items: list[ApplicationSummary]


class TransitionOut(BaseModel):
    from_: ApplicationState = Field(
        serialization_alias="from", validation_alias=AliasChoices("from", "from_")
    )
    to: ApplicationState
    actor: str
    reason: str
    at: datetime


class DocumentOut(BaseModel):
    name: str
    pages: int


class BoxOut(BaseModel):
    """Fractions of the page's width and height, from the top left."""

    x0: float
    y0: float
    x1: float
    y1: float


class PlaceOut(BaseModel):
    """The line on a page that something was read from."""

    document: str
    page: int
    quote: str
    boxes: list[BoxOut]  # empty if the words aren't on the page


class CorrectionOut(BaseModel):
    actor: str
    reason: str
    at: datetime


class FieldOut(BaseModel):
    """One fact, with the officer's value in place of the model's once they corrected it."""

    name: str  # "invoice_total", "monthly_inflows[2]"
    label: str
    kind: Literal["text", "int", "date", "money"]
    value: str | None
    currency: str | None
    verdict: Verdict
    needs_review: bool  # an officer has to confirm or correct it before scoring
    place: PlaceOut | None
    corrected: CorrectionOut | None


class AlertOut(BaseModel):
    """Something about the pack itself rather than one field, like text written to an AI."""

    verdict: Verdict
    message: str
    place: PlaceOut | None


class HardStopOut(BaseModel):
    rule: str
    outcome: Outcome
    clause: str
    reason: str
    fields: list[str]


class FactorOut(BaseModel):
    name: str
    label: str
    value: str | None
    points: int
    max_points: int
    clause: str
    reason: str
    fields: list[str]


class ScoreOut(BaseModel):
    outcome: Outcome
    score: int
    hard_stops: list[HardStopOut]
    factors: list[FactorOut]
    missing: list[str]
    version: str
    scored_on: date


class ReasonOut(BaseModel):
    text: str
    clause: str
    clause_title: str
    clause_text: str
    fields: list[str]


class OverrideOut(BaseModel):
    outcome: Outcome
    actor: str
    reason: str
    at: datetime


class DecisionOut(BaseModel):
    proposed: Outcome  # the scorecard's answer, never edited
    final: Outcome | None  # null while a Refer waits for an officer
    reasons: list[ReasonOut]
    memo: str
    override: OverrideOut | None


class ApplicationDetail(BaseModel):
    id: str
    state: ApplicationState
    version: int  # send it back with an officer's action; a stale one gets 409
    history: list[TransitionOut]
    documents: list[DocumentOut]
    fields: list[FieldOut]
    alerts: list[AlertOut]
    score: ScoreOut | None
    decision: DecisionOut | None


class _OfficerAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    version: int
    # Postgres text can't hold a NUL, so refuse it here with a 422.
    reason: str = Field(min_length=1, max_length=1000, pattern=r"^[^\x00]*$")


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    value: str | None  # null: the pack doesn't state it
    currency: str | None = None


class ExtractionReviewIn(_OfficerAction):
    """Must name every field with needs_review, even when the value was right."""

    corrections: list[CorrectionIn]


class DecisionIn(_OfficerAction):
    outcome: Literal[Outcome.FUND, Outcome.DECLINE]
