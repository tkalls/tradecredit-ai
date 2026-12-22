"""The extraction schema: every value has evidence, money is exact, nothing extra gets in."""

from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.extraction import (
    DateField,
    Evidence,
    ExtractedApplication,
    IntField,
    MoneyField,
    TextField,
)

QUOTE = Evidence(document="proforma_invoice.pdf", page=1, quote="Total: TZS 12,500,000.00")
EVIDENCE = QUOTE.model_dump()

SCORECARD_FIELDS = {
    "applicant_name",
    "tax_id",
    "registration_number",
    "supplier_name",
    "supplier_country",
    "invoice_total",
    "requested_amount",
    "registration_date",
    "monthly_inflows",
    "operating_income",
    "annual_debt_service",
    "current_assets",
    "current_liabilities",
    "cash_margin",
    "facility_type",
    "tenor_days",
    "incoterm",
}


def test_a_value_without_evidence_is_rejected() -> None:
    with pytest.raises(ValidationError):
        TextField(value="TZ-0001", confidence=0.9, evidence=None)


def test_evidence_without_a_value_is_rejected() -> None:
    with pytest.raises(ValidationError):
        TextField(value=None, confidence=0.9, evidence=QUOTE)


def test_a_field_the_documents_dont_have_is_none_with_no_evidence() -> None:
    field = TextField(value=None, confidence=0.8, evidence=None)

    assert field.value is None, "absent is allowed: never guess"


def test_money_is_decimal_not_float() -> None:
    field = MoneyField.model_validate(
        {"amount": "12500000.00", "currency": "TZS", "confidence": 0.9, "evidence": EVIDENCE}
    )

    assert field.amount == Decimal("12500000.00"), "money round-trips exactly"
    assert isinstance(field.amount, Decimal), "never a float"


def test_a_currency_must_be_three_capitals() -> None:
    with pytest.raises(ValidationError):
        MoneyField.model_validate(
            {"amount": "1.00", "currency": "tzs", "confidence": 0.9, "evidence": EVIDENCE}
        )


def test_an_amount_needs_a_currency() -> None:
    with pytest.raises(ValidationError):
        MoneyField.model_validate(
            {"amount": "1.00", "currency": None, "confidence": 0.9, "evidence": EVIDENCE}
        )


def test_confidence_stays_between_0_and_1() -> None:
    with pytest.raises(ValidationError):
        IntField(value=90, confidence=1.5, evidence=QUOTE)


def test_dates_are_iso() -> None:
    field = DateField.model_validate(
        {"value": "2019-03-01", "confidence": 0.9, "evidence": EVIDENCE}
    )

    assert field.value is not None and field.value.isoformat() == "2019-03-01", "ISO in, date out"


def test_unknown_keys_are_rejected() -> None:
    with pytest.raises(ValidationError):
        TextField.model_validate({"value": None, "confidence": 0.5, "evidence": None, "guess": "x"})


def test_the_schema_has_every_scorecard_field() -> None:
    assert set(ExtractedApplication.model_fields) == SCORECARD_FIELDS, (
        "a dropped or extra field should be a decision in the PR, not a surprise"
    )


def test_the_json_schema_closes_every_object() -> None:
    def objects(node: Any) -> list[dict[str, Any]]:
        if isinstance(node, dict):
            found = [node] if node.get("type") == "object" else []
            return found + [o for value in node.values() for o in objects(value)]
        if isinstance(node, list):
            return [o for item in node for o in objects(item)]
        return []

    schema = ExtractedApplication.model_json_schema()

    for obj in objects(schema):
        assert obj.get("additionalProperties") is False, f"open object: {obj.get('title')}"
