"""Contract tests for the stores a stage writes to: what went in comes back equal."""

from datetime import date
from decimal import Decimal

import pytest

from app.adapters.fake_llm import FAKE_USAGE
from app.adapters.stores import Stores, open_stores
from app.config import Settings
from app.domain.decision import Decision, Reason
from app.domain.documents import ParsedDocument
from app.domain.evidence import FieldCheck, Verdict
from app.domain.extraction import (
    DateField,
    Evidence,
    ExtractedApplication,
    IntField,
    MoneyField,
    TextField,
)
from app.domain.ports import ExtractionRecord
from app.domain.score import Factor, HardStop, Outcome, ScoreResult

# A .txt upload can hold a NUL, and Postgres refuses one in its text and jsonb types.
PAGE = "Jumla ya ankara: TZS 1,000.10 \u2713 \x00"
SEEN = Evidence(document="invoice.pdf", page=1, quote=PAGE)
MONEY = MoneyField(confidence=0.1, evidence=SEEN, amount=Decimal("1000.10"), currency="TZS")
TEXT = TextField(confidence=1, evidence=SEEN, value="Zyvq Imports Ltd (synthetic)")
NOTHING = MoneyField(confidence=0, evidence=None, amount=None)

EXTRACTION = ExtractionRecord(
    application_id="app-1",
    result=ExtractedApplication(
        applicant_name=TEXT,
        tax_id=TEXT,
        registration_number=TEXT,
        supplier_name=TEXT,
        supplier_country=TEXT,
        invoice_total=MONEY,
        requested_amount=MONEY,
        registration_date=DateField(confidence=0.9, evidence=SEEN, value=date(2019, 3, 20)),
        monthly_inflows=[MONEY, NOTHING],
        operating_income=MONEY,
        annual_debt_service=MONEY,
        current_assets=MONEY,
        current_liabilities=MONEY,
        cash_margin=NOTHING,
        facility_type=TEXT,
        tenor_days=IntField(confidence=0.9, evidence=SEEN, value=90),
        incoterm=TextField(confidence=0, evidence=None, value=None),
    ),
    checks=(
        FieldCheck("invoice_total", Verdict.OK, span=(17, 29), page=1),
        FieldCheck("incoterm", Verdict.ABSENT),
    ),
    usage=FAKE_USAGE,
    fingerprint="0123456789ab",
)
SCORE = ScoreResult(
    application_id="app-1",
    outcome=Outcome.REFER,
    score=55,
    hard_stops=(HardStop("missing_kyc", Outcome.REFER, "2.1", "no tax ID", ("tax_id",)),),
    factors=(
        Factor("current_ratio", Decimal("1.50"), 10, 20, "3.4", "above 1.2", ("current_assets",)),
        Factor("cash_margin", None, 0, 10, "3.6", "not stated", ("cash_margin",)),
    ),
    missing=("cash_margin",),
    version="1",
    scored_on=date(2026, 12, 22),
)
DECISION = Decision(
    "app-1", Outcome.REFER, (Reason("no tax ID", "2.1", ("tax_id",)),), "Refer: no tax ID."
)


@pytest.fixture(params=["memory", "postgres"])
def stores(request: pytest.FixtureRequest) -> Stores:
    url = ""
    if request.param == "postgres":
        request.getfixturevalue("engine")  # empties the tables
        url = request.getfixturevalue("database_url")
    return open_stores(Settings(anthropic_api_key="", model="", effort="", database_url=url))


def test_parsed_text_comes_back_equal_and_parsing_again_replaces_it(stores: Stores) -> None:
    invoice = ParsedDocument("invoice.txt", (PAGE, ""), "pymupdf-test")
    form = ParsedDocument("form.pdf", ("page 1",), "pymupdf-test")

    stores.parsed.put("app-1", [invoice, form])
    assert stores.parsed.get("app-1") == [invoice, form], "every character, in the same order"

    stores.parsed.put("app-1", [form])
    assert stores.parsed.get("app-1") == [form], "the last parse wins"
    with pytest.raises(KeyError):
        stores.parsed.get("app-2")


def test_an_extraction_comes_back_equal(stores: Stores) -> None:
    stores.extractions.put(EXTRACTION)

    kept = stores.extractions.get("app-1")

    assert kept == EXTRACTION
    assert str(kept.result.invoice_total.amount) == "1000.10", "to the last printed zero"
    assert kept.checks[0].verdict is Verdict.OK, "a real enum, so `is` keeps working"
    with pytest.raises(KeyError):
        stores.extractions.get("app-2")


def test_a_score_comes_back_equal_and_scoring_again_replaces_it(stores: Stores) -> None:
    declined = ScoreResult("app-1", Outcome.DECLINE, 0, (), (), (), "2", date(2026, 12, 23))

    stores.scores.put(SCORE)
    kept = stores.scores.get("app-1")
    assert kept == SCORE
    assert str(kept.factors[0].value) == "1.50", "to the last zero, so a screen shows the same"
    assert kept.outcome is Outcome.REFER, "a real enum, so `is` keeps working"

    stores.scores.put(declined)
    assert stores.scores.get("app-1") == declined, "the last score wins"
    with pytest.raises(KeyError):
        stores.scores.get("app-2")


def test_a_decision_comes_back_equal(stores: Stores) -> None:
    stores.decisions.put(DECISION)

    assert stores.decisions.get("app-1") == DECISION
    with pytest.raises(KeyError):
        stores.decisions.get("app-2")
