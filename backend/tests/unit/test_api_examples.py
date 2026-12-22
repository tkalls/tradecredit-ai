"""The example responses the review desk is built against really are what the API's shapes allow."""

from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from app.api.schemas import ApplicationDetail, ApplicationList, DecisionIn, ExtractionReviewIn

EXAMPLES = Path(__file__).parents[1] / "examples"


@pytest.mark.parametrize(
    ("name", "shape"),
    [
        ("application_refer", ApplicationDetail),
        ("application_review", ApplicationDetail),
        ("applications", ApplicationList),
    ],
)
def test_an_example_survives_the_round_trip(name: str, shape: type[BaseModel]) -> None:
    text = (EXAMPLES / f"{name}.json").read_text(encoding="utf-8")

    again = shape.model_validate_json(text).model_dump_json(by_alias=True)

    assert shape.model_validate_json(again) == shape.model_validate_json(text)


def test_every_field_a_reason_points_at_is_on_the_application() -> None:
    text = (EXAMPLES / "application_refer.json").read_text(encoding="utf-8")
    detail = ApplicationDetail.model_validate_json(text)
    assert detail.score is not None and detail.decision is not None
    known = {field.name for field in detail.fields}

    pointed_at = [stop.fields for stop in detail.score.hard_stops]
    pointed_at += [factor.fields for factor in detail.score.factors]
    pointed_at += [reason.fields for reason in detail.decision.reasons]
    assert pointed_at and {name for names in pointed_at for name in names} <= known


@pytest.mark.parametrize("reason", ["", "   "])
def test_an_officer_must_say_why(reason: str) -> None:
    with pytest.raises(ValidationError):
        ExtractionReviewIn.model_validate({"version": 1, "reason": reason, "corrections": []})


def test_the_officers_call_is_fund_or_decline() -> None:
    with pytest.raises(ValidationError):
        DecisionIn.model_validate({"version": 1, "reason": "not sure", "outcome": "REFER"})
