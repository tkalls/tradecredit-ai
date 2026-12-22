"""One invented loan application: the facts a pack states, and what else its papers print."""

import calendar
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str


type Fact = str | int | date | Money | tuple[Money, ...] | None


@dataclass(frozen=True)
class Facts:
    """The field names of app.domain.facts.CreditFacts, which this package may not import."""

    applicant_name: str
    tax_id: str | None
    registration_number: str
    supplier_name: str
    supplier_country: str
    invoice_total: Money
    requested_amount: Money
    registration_date: date
    monthly_inflows: tuple[Money, ...]  # in statement order
    operating_income: Money
    annual_debt_service: Money
    current_assets: Money
    current_liabilities: Money
    cash_margin: Money
    facility_type: str
    tenor_days: int
    incoterm: str

    def items(self) -> list[tuple[str, Fact]]:
        return [(field.name, getattr(self, field.name)) for field in fields(self)]


@dataclass(frozen=True)
class Goods:
    description: str
    quantity: int
    unit_price: Decimal

    @property
    def amount(self) -> Decimal:
        return self.quantity * self.unit_price


@dataclass(frozen=True)
class Loan:
    id: str
    applied_on: date
    invoiced_on: date
    facts: Facts
    address: str
    bank: str
    invoice_number: str
    account_number: str
    goods: tuple[Goods, ...]
    revenue: Decimal  # in the account's currency, like the balances
    opening_balance: Decimal
    outflows: tuple[Decimal, ...]

    @property
    def account_currency(self) -> str:
        return self.facts.monthly_inflows[0].currency

    @property
    def month_ends(self) -> tuple[date, ...]:
        """The last day of each statement month: the full months before the application."""
        count = len(self.facts.monthly_inflows)
        last = self.applied_on.year * 12 + self.applied_on.month - 2
        months = [divmod(last - back, 12) for back in range(count - 1, -1, -1)]
        return tuple(date(y, m + 1, calendar.monthrange(y, m + 1)[1]) for y, m in months)

    @property
    def closing_balances(self) -> tuple[Decimal, ...]:
        balance, closing = self.opening_balance, []
        for inflow, outflow in zip(self.facts.monthly_inflows, self.outflows, strict=True):
            balance += inflow.amount - outflow
            closing.append(balance)
        return tuple(closing)
