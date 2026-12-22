"""A score or decision that could never be right can't be built at all."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.domain.decision import Correction, Decision, Override, Reason, final_outcome
from app.domain.score import Factor, HardStop, Outcome, ScoreResult

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
SANCTIONED = HardStop("sanctioned", Outcome.DECLINE, "2.2", "on the list", ("supplier_country",))
NO_TAX_ID = HardStop("missing_kyc", Outcome.REFER, "2.1", "no tax ID", ("tax_id",))


def result(**changes: Any) -> ScoreResult:
    good: dict[str, Any] = {
        "application_id": "app-1",
        "outcome": Outcome.FUND,
        "score": 80,
        "hard_stops": (),
        "factors": (),
        "missing": (),
        "version": "1",
        "scored_on": date(2026, 12, 22),
    }
    return ScoreResult(**{**good, **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"missing": ("current_assets",)},
        {"hard_stops": (NO_TAX_ID,)},
        {"hard_stops": (SANCTIONED,), "outcome": Outcome.REFER},
        {"score": 101},
    ],
    ids=["a blank fact", "a hard stop", "a declining stop softened to Refer", "over 100"],
)
def test_an_impossible_score_is_refused(changes: dict[str, Any]) -> None:
    assert result().outcome is Outcome.FUND, "the same result without the change is fine"
    with pytest.raises(ValueError):
        result(**changes)


def test_a_missing_fact_scores_nothing() -> None:
    with pytest.raises(ValueError, match="can't earn points"):
        Factor("current_ratio", None, 5, 10, "3.4", "not stated", ("current_assets",))
    with pytest.raises(ValueError, match="0 to 10"):
        Factor("current_ratio", Decimal(9), 11, 10, "3.4", "too generous", ("current_assets",))


def test_a_hard_stop_cannot_fund() -> None:
    with pytest.raises(ValueError, match="can't fund"):
        HardStop("lucky", Outcome.FUND, "2.9", "", ())


def test_only_a_refer_waits_for_the_officer() -> None:
    reasons = (Reason("cash flow covers the debt", "3.3", ("operating_income",)),)
    fund = Decision("app-1", Outcome.FUND, reasons, "memo")
    refer = Decision("app-1", Outcome.REFER, reasons, "memo")
    call = Override(Outcome.DECLINE, "officer-1", "invoice looks altered", NOW)

    assert final_outcome(fund, None) is Outcome.FUND
    assert final_outcome(refer, None) is None, "nobody has decided yet"
    assert final_outcome(refer, call) is Outcome.DECLINE
    assert refer.proposed is Outcome.REFER, "the machine's answer stays on record"


def test_a_decision_needs_a_reason_and_a_person_must_sign() -> None:
    with pytest.raises(ValueError, match="at least one reason"):
        Decision("app-1", Outcome.FUND, (), "memo")
    with pytest.raises(ValueError, match="name and a reason"):
        Override(Outcome.FUND, "officer-1", "  ", NOW)
    with pytest.raises(ValueError, match="Fund or Decline"):
        Override(Outcome.REFER, "officer-1", "not sure", NOW)
    with pytest.raises(ValueError, match="timezone"):
        Correction("tax_id", None, None, "officer-1", "blank on the page", datetime(2026, 12, 22))
