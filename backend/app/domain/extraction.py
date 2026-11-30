"""What the LLM extracts from an application pack, and the evidence it must give for each field.

Every field carries the quote it was read from, so code can check the quote is really in the
document before anything is scored (design section 6). The LLM extracts raw facts only; code
computes every ratio.
"""

from datetime import date
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1"  # bump on any field change; it goes into the eval fingerprint

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class Evidence(BaseModel):
    """Where a value was read: the file, the page, and the words copied exactly as printed."""

    model_config = _FROZEN

    document: str = Field(min_length=1)
    page: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=300)


class _Extracted(BaseModel):
    """A value found in the documents (with evidence), or None (without)."""

    model_config = _FROZEN

    confidence: float = Field(ge=0, le=1)
    evidence: Evidence | None

    def _found(self) -> bool:
        raise NotImplementedError

    @model_validator(mode="after")
    def _value_needs_evidence(self) -> Self:
        if self._found() != (self.evidence is not None):
            raise ValueError("a value needs evidence, and evidence needs a value")
        return self


class TextField(_Extracted):
    value: str | None

    def _found(self) -> bool:
        return self.value is not None


class IntField(_Extracted):
    value: int | None

    def _found(self) -> bool:
        return self.value is not None


class DateField(_Extracted):
    value: date | None

    def _found(self) -> bool:
        return self.value is not None


class MoneyField(_Extracted):
    amount: Decimal | None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")

    def _found(self) -> bool:
        return self.amount is not None

    @model_validator(mode="after")
    def _amount_needs_currency(self) -> Self:
        if (self.amount is None) != (self.currency is None):
            raise ValueError("an amount needs a currency, and a currency needs an amount")
        return self


# Your turn: type ExtractedApplication below (brief 04, "Tobi types this").
class ExtractedApplication(BaseModel):
    """What the scorecard will read. Raw facts only; code computes every ratio."""

    model_config = _FROZEN

    # hard stops
    tax_id: TextField
    registration_number: TextField
    supplier_name: TextField
    supplier_country: TextField
    invoice_total: MoneyField
    requested_amount: MoneyField

    # factor inputs
    registration_date: DateField
    monthly_inflows: list[MoneyField]  # one per statement month
    operating_income: MoneyField
    annual_debt_service: MoneyField
    current_assets: MoneyField
    current_liabilities: MoneyField
    cash_margin: MoneyField

    # other
    facility_type: TextField
    tenor_days: IntField
    incoterm: TextField
