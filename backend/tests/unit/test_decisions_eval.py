"""The two decision evals say what they claim to, on cases small enough to work out by hand."""

import json
from datetime import date
from pathlib import Path
from typing import Any

from app.adapters.policy_file import load_policy
from app.domain.facts import CreditFacts, Money
from app.domain.score import Outcome, ScoreResult
from synthetic.v3.book import draw
from tests.evals.answer_key import to_extracted
from tests.evals.decisions import Scored, agreement_report, credit_facts, score_book, separation

DEMO = Path(__file__).parents[3] / "data" / "synthetic" / "v3" / "packs" / "demo"
_, REFERENCE = load_policy()


def scored(points: int, defaulted: bool) -> Scored:
    outcome = Outcome.FUND if points >= 70 else Outcome.REFER
    result = ScoreResult("a", outcome, points, (), (), (), "1", date(2026, 12, 22))
    return Scored(result, defaulted)


def test_separation_is_one_when_every_failure_scored_lower_and_half_when_scores_say_nothing() -> (
    None
):
    perfect = [scored(90, False), scored(80, False), scored(20, True)]
    useless = [scored(50, False), scored(50, True)]

    assert separation(perfect) == 1.0
    assert separation(useless) == 0.5, "a tie is a coin toss"


def test_a_generated_company_reaches_the_scorecard_with_nothing_lost() -> None:
    book = list(draw(31, 5))

    facts = credit_facts(book[0].loan.facts)
    assert isinstance(facts.requested_amount, Money) and len(facts.monthly_inflows) == 12
    assert all(isinstance(month, Money) for month in facts.monthly_inflows)
    assert facts != CreditFacts() and len(score_book(book, REFERENCE)) == 5


def record(pack: str, verdict: str = "OK", **changed: dict[str, Any]) -> dict[str, Any]:
    key = json.loads((DEMO / pack / "expected.json").read_text(encoding="utf-8"))["fields"]
    extracted = to_extracted(key).model_dump(mode="json")
    for name, change in changed.items():
        extracted[name] = {**extracted[name], **change}
    checks = [{"field": "invoice_total", "verdict": verdict}]
    return {"pack": pack, "answer_key": key, "extracted": extracted, "checks": checks}


def test_a_wrong_decision_nobody_checked_is_told_apart_from_one_a_person_will_see(
    tmp_path: Path,
) -> None:
    lower = {"amount": "1.00"}  # an invoice of one dollar can't cover the request
    for name, saved in {
        "a-right": record("fund"),
        "b-wrong": record("fund", invoice_total=lower),
        "c-caught": record("fund", "WRONG_LABEL", invoice_total=lower),
        "d-broken": {"pack": "fund", "error": "LLMOutputInvalid"},
    }.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(saved), encoding="utf-8")

    report = agreement_report(tmp_path, REFERENCE)

    assert "1 decided, same" in report and "1 decided, different" in report
    assert "1 sent to a person, would be different" in report
    assert "1 failed to extract" in report, "a failure is counted, never dropped"
