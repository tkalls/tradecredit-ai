"""The facts a credit decision reads: extracted values with the officer's corrections applied.

The scorecard reads only this, so it scores a PDF pack and a row of the structured dataset the
same way, and it never sees a quote or a model's confidence.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.domain.decision import Correction
from app.domain.extraction import (
    DateField,
    ExtractedApplication,
    IntField,
    MoneyField,
    TextField,
)

MAX_MONTHS = 36
_MONTH = re.compile(r"monthly_inflows\[(\d{1,2})\]")
_CURRENCY = re.compile(r"[A-Z]{3}")


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: str


type Fact = str | int | date | Money | None


@dataclass(frozen=True, slots=True)
class CreditFacts:
    """None means the pack doesn't state it. Never a guess, never a zero."""

    applicant_name: str | None = None
    tax_id: str | None = None
    registration_number: str | None = None
    supplier_name: str | None = None
    supplier_country: str | None = None
    invoice_total: Money | None = None
    requested_amount: Money | None = None
    registration_date: date | None = None
    monthly_inflows: tuple[Money | None, ...] = ()  # in statement order
    operating_income: Money | None = None
    annual_debt_service: Money | None = None
    current_assets: Money | None = None
    current_liabilities: Money | None = None
    cash_margin: Money | None = None
    facility_type: str | None = None
    tenor_days: int | None = None
    incoterm: str | None = None


class BadCorrection(ValueError):
    """A correction for a field that doesn't exist, or a value that field can't hold."""


def read_correction(field: str, value: str | None, currency: str | None) -> Fact:
    """The fact an officer typed, or BadCorrection. The API calls this before it saves one."""
    month = _MONTH.fullmatch(field)
    if month and int(month[1]) >= MAX_MONTHS:
        raise BadCorrection(f"{field}: statements go up to {MAX_MONTHS} months")
    schema = ExtractedApplication.model_fields.get(field)
    kind = MoneyField if month else schema.annotation if schema else None
    if kind not in (TextField, IntField, DateField, MoneyField):
        raise BadCorrection(f"{field}: no such field")
    if (currency is not None) != (kind is MoneyField and value is not None):
        raise BadCorrection(f"{field}: an amount needs a currency, and only an amount has one")
    if value is None:
        return None
    text = value.strip()
    try:
        if kind is MoneyField:
            return _money(text, currency or "")
        if kind is IntField:
            return int(text)
        if kind is DateField:
            return date.fromisoformat(text)
    except (ValueError, InvalidOperation) as error:
        raise BadCorrection(f"{field}: can't read {value!r}") from error
    if not text:
        raise BadCorrection(f"{field}: blank; send null if the pack doesn't state it")
    return text


def _money(amount: str, currency: str) -> Money:
    number = Decimal(amount)
    if not number.is_finite() or not _CURRENCY.fullmatch(currency):
        raise ValueError(amount)
    return Money(number, currency)


def facts_from(result: ExtractedApplication, corrections: Iterable[Correction] = ()) -> CreditFacts:
    """The extraction as plain facts. A later correction to the same field wins."""
    facts: dict[str, Any] = {
        name: _plain(getattr(result, name))
        for name in ExtractedApplication.model_fields
        if name != "monthly_inflows"
    }
    months: dict[int, Any] = {i: _plain(entry) for i, entry in enumerate(result.monthly_inflows)}
    for correction in corrections:
        value = read_correction(correction.field, correction.value, correction.currency)
        if month := _MONTH.fullmatch(correction.field):
            months[int(month[1])] = value
        else:
            facts[correction.field] = value
    return CreditFacts(monthly_inflows=tuple(months[i] for i in sorted(months)), **facts)


def _plain(field: TextField | IntField | DateField | MoneyField) -> Fact:
    if isinstance(field, MoneyField):
        if field.amount is None or field.currency is None:
            return None
        return Money(field.amount, field.currency)
    return field.value
