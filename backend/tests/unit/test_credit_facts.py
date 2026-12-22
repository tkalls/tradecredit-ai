"""Facts are the extraction with the officer's corrections on top, and nothing invented."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.decision import Correction
from app.domain.facts import BadCorrection, CreditFacts, Money, facts_from, read_correction
from tests.unit.test_extract_stage import APPLICATION


def fixed(field: str, value: str | None, currency: str | None = None) -> Correction:
    at = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
    return Correction(field, value, currency, actor="officer-1", reason="read the page", at=at)


def test_every_extracted_value_comes_through_as_a_plain_fact() -> None:
    facts = facts_from(APPLICATION)

    assert facts.requested_amount == Money(Decimal("10000000.00"), "TZS")
    assert facts.registration_date == date(2019, 3, 20)
    assert facts.monthly_inflows == (
        Money(Decimal("4100000.00"), "TZS"),
        Money(Decimal("3900000.00"), "TZS"),
    ), "months stay in statement order"
    assert facts.incoterm is None, "absent stays absent"


def test_a_correction_replaces_the_extracted_value_and_the_last_one_wins() -> None:
    corrections = [
        fixed("invoice_total", "9000000", "TZS"),
        fixed("invoice_total", "9500000", "TZS"),
        fixed("tax_id", None),
    ]

    facts = facts_from(APPLICATION, corrections)

    assert facts.invoice_total == Money(Decimal("9500000"), "TZS")
    assert facts.tax_id is None, "an officer can say the pack doesn't state it"
    assert facts.supplier_country == "Qevzland", "a field nobody touched is unchanged"


def test_a_month_can_be_corrected_or_added() -> None:
    facts = facts_from(
        APPLICATION,
        [fixed("monthly_inflows[1]", "1", "TZS"), fixed("monthly_inflows[2]", "2", "TZS")],
    )

    amounts = [month.amount for month in facts.monthly_inflows if month]
    assert amounts == [Decimal("4100000.00"), 1, 2], "month 2 replaced, the dropped month 3 added"


@pytest.mark.parametrize(
    ("field", "value", "currency"),
    [
        ("shoe_size", "42", None),
        ("monthly_inflows", "1", "TZS"),
        ("monthly_inflows[36]", "1", "TZS"),
        ("invoice_total", "100", None),
        ("invoice_total", "a lot", "TZS"),
        ("invoice_total", "NaN", "TZS"),
        ("invoice_total", "100", "tzs"),
        ("tax_id", "SYN-1", "TZS"),
        ("tax_id", "  ", None),
        ("tenor_days", "ninety", None),
        ("registration_date", "20/03/2019", None),
    ],
)
def test_a_value_the_field_cannot_hold_is_refused(
    field: str, value: str, currency: str | None
) -> None:
    with pytest.raises(BadCorrection):
        read_correction(field, value, currency)


def test_facts_start_out_unknown() -> None:
    assert CreditFacts().invoice_total is None and CreditFacts().monthly_inflows == ()
