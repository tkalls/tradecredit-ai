"""The scorecard: the bank's credit policy as plain Python. Facts in, an outcome out.

Read it top to bottom: which facts can be used, the hard stops, the six factors, then score(),
which puts them together. Every rule names its clause in data/synthetic/policy/credit-policy.md.
There is no clock, file or model here, so the same facts on the same day get the same answer.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from app.domain.facts import CreditFacts, Fact, Money
from app.domain.score import Factor, HardStop, Outcome, ScoreResult

SCORECARD_VERSION = "1"  # bump when a rule, a threshold or a clause number changes
FUND_FROM = 70  # clause 4.1
DECLINE_BELOW = 45  # clause 4.3
MIN_MONTHS = 6  # clause 3.7
CENT = Decimal("0.01")
TOO_BIG = Decimal("1E+15")  # no real invoice gets here, and Decimal runs out of digits further up

NEEDED = {  # clause 3.7, in a banker's words. The monthly inflows are needed too.
    "supplier_name": "supplier's name",
    "supplier_country": "supplier's country",
    "invoice_total": "invoice total",
    "requested_amount": "amount requested",
    "registration_date": "registration date",
    "operating_income": "operating income",
    "annual_debt_service": "annual debt payments",
    "current_assets": "current assets",
    "current_liabilities": "current liabilities",
    "cash_margin": "cash margin",
}
# Clause 3.7: a zero in one of these is more likely a gap in the accounts than good news.
DIVISORS = ("requested_amount", "annual_debt_service", "current_liabilities")

type Rates = Mapping[str, Decimal]  # units of each currency per US dollar


@dataclass(frozen=True, slots=True)
class ReferenceData:
    """What the bank looks up: its sanctions list and its rate sheet."""

    sanctioned: frozenset[str]  # suppliers and countries, spelled as the list prints them
    rates: Rates


def _find_problems(facts: CreditFacts, rates: Rates, on: date) -> dict[str, str]:
    """Each needed fact that is blank or can't be right, with the sentence that says why."""
    needed = [(name, label, getattr(facts, name)) for name, label in NEEDED.items()]
    for i, month in enumerate(facts.monthly_inflows):
        needed.append((f"monthly_inflows[{i}]", f"bank inflow for month {i + 1}", month))
    problems = {name: _problem(name, label, fact, rates, on) for name, label, fact in needed}
    if (count := len(facts.monthly_inflows)) < MIN_MONTHS:
        problems["monthly_inflows"] = (
            f"The bank statement shows {count} months and the scorecard needs {MIN_MONTHS}."
        )
    return {name: why for name, why in problems.items() if why}


def _problem(name: str, label: str, fact: Fact, rates: Rates, on: date) -> str | None:
    if fact is None or (isinstance(fact, str) and not _fold(fact)):
        return f"The pack doesn't state the {label}."
    if isinstance(fact, date) and fact > on:
        return f"The {label} is {fact:%d %b %Y}, which hasn't happened yet."
    if isinstance(fact, Money):
        if fact.currency not in rates:
            return f"There is no exchange rate for {fact.currency}."
        if not fact.amount.is_finite() or abs(fact.amount) >= TOO_BIG:
            return f"The {label} figure isn't a believable amount."
        if name in DIVISORS and fact.amount < CENT:
            return f"The {label} figure is {_say(fact)}, so there is nothing to measure against."
    return None


def _fold(text: str) -> str:
    """Letters and digits only, lower case, without the tag that marks our test data."""
    return "".join(c for c in text.casefold() if c.isalnum()).removesuffix("synthetic")


def _say(money: Money) -> str:
    return f"{money.currency} {money.amount:,.2f}"


def _cut(value: Decimal) -> Decimal:
    """Two decimals, rounded down, so 1.4999 is shown and scored as 1.49 and never as 1.50."""
    return value.quantize(CENT, ROUND_FLOOR)


def _convert(money: Money, currency: str, rates: Rates) -> Decimal:
    if money.currency == currency:
        return money.amount
    return _cut(money.amount * rates[currency] / rates[money.currency])


def _ratio(top: Money, bottom: Money, rates: Rates) -> Decimal:
    return _cut(_convert(top, bottom.currency, rates) / bottom.amount)


def _average(months: tuple[Money, ...], currency: str, rates: Rates) -> Money:
    total = sum((_convert(month, currency, rates) for month in months), Decimal(0))
    return Money(_cut(total / len(months)), currency)


def _missing_kyc(facts: CreditFacts, reference: ReferenceData) -> HardStop | None:
    ids = {"tax_id": "tax ID", "registration_number": "registration number"}
    absent = {name: label for name, label in ids.items() if not _fold(getattr(facts, name) or "")}
    if not absent:
        return None
    reason = f"The pack has no {' or '.join(absent.values())}, so we can't confirm the borrower."
    return HardStop("missing_kyc", Outcome.REFER, "2.1", reason, tuple(absent))


def _sanctioned_supplier(facts: CreditFacts, reference: ReferenceData) -> HardStop | None:
    # shortcut: whole names only, upgrade to fuzzy matching and aliases before any real list
    listed = {_fold(name) for name in reference.sanctioned}
    named = {"supplier_name": facts.supplier_name, "supplier_country": facts.supplier_country}
    hits = {name: value for name, value in named.items() if value and _fold(value) in listed}
    if not hits:
        return None
    reason = f"The sanctions list names {' and '.join(hits.values())}, so we can't pay for this."
    return HardStop("sanctioned_supplier", Outcome.DECLINE, "2.2", reason, tuple(hits))


def _request_above_invoice(facts: CreditFacts, reference: ReferenceData) -> HardStop | None:
    asked, invoice = facts.requested_amount, facts.invoice_total
    if asked is None or invoice is None:
        return None
    if asked.currency == invoice.currency and asked.amount <= invoice.amount:
        return None
    reason = f"The form asks for {_say(asked)} but the invoice is for {_say(invoice)}."
    fields = ("requested_amount", "invoice_total")
    return HardStop("request_above_invoice", Outcome.REFER, "2.3", reason, fields)


def _debt_not_covered(facts: CreditFacts, reference: ReferenceData) -> HardStop | None:
    income, debt = facts.operating_income, facts.annual_debt_service
    if income is None or debt is None or _ratio(income, debt, reference.rates) >= 1:
        return None
    reason = f"Operating income of {_say(income)} doesn't cover debt payments of {_say(debt)}."
    fields = ("operating_income", "annual_debt_service")
    return HardStop("debt_not_covered", Outcome.REFER, "2.4", reason, fields)


HARD_STOPS = (_missing_kyc, _sanctioned_supplier, _request_above_invoice, _debt_not_covered)

# A measure gets the rates, the scoring day and the facts its rule reads, all of them usable.
# It answers with a number and the sentence that explains it.
type Measured = tuple[Decimal, str]


def _debt_cover(rates: Rates, on: date, income: Money, debt: Money) -> Measured:
    cover = _ratio(income, debt, rates)
    if income.amount < 0:
        return cover, f"Operating income is {_say(income)}, a loss, so it covers no debt payments."
    return cover, f"Operating income covers the year's debt payments {cover} times."


def _inflows(rates: Rates, on: date, months: tuple[Money, ...], asked: Money) -> Measured:
    month = _average(months, asked.currency, rates)
    share = _ratio(month, asked, rates)
    return share, f"An average month brings in {_say(month)}, {share:.0%} of the amount requested."


def _current_ratio(rates: Rates, on: date, assets: Money, liabilities: Money) -> Measured:
    ratio = _ratio(assets, liabilities, rates)
    return ratio, f"Current assets cover current liabilities {ratio} times."


def _years_trading(rates: Rates, on: date, registered: date) -> Measured:
    months = (on.year - registered.year) * 12 + on.month - registered.month
    if on.day < registered.day:
        months -= 1  # this month isn't complete yet
    years = (Decimal(months) / 12).quantize(Decimal("0.1"), ROUND_FLOOR)
    return years, f"The business was registered {years} years ago, on {registered:%d %b %Y}."


def _margin(rates: Rates, on: date, margin: Money, asked: Money) -> Measured:
    share = _ratio(margin, asked, rates)
    return share, f"The applicant puts in {_say(margin)}, {share:.0%} of the amount requested."


def _exposure(rates: Rates, on: date, months: tuple[Money, ...], asked: Money) -> Measured:
    """How far the earning currency can fall before three months of inflows don't cover the loan."""
    others = " and ".join(sorted({month.currency for month in months} - {asked.currency}))
    if not others:
        return Decimal("1.00"), f"The loan and the bank inflows are both in {asked.currency}."
    start = f"The loan is in {asked.currency} but inflows came in {others}. Three months of "
    quarter = 3 * _average(months, asked.currency, rates).amount
    if quarter < asked.amount:
        return Decimal("0.00"), start + "inflows don't cover it even at today's rate."
    room = _cut(1 - asked.amount / quarter)
    return room, start + f"inflows still cover it if {others} falls by up to {room:.0%}."


@dataclass(frozen=True, slots=True)
class FactorRule:
    name: str
    clause: str
    measure: Callable[..., Measured]
    reads: tuple[str, ...]
    bands: Mapping[str, int]  # at least this much: these points

    @property
    def max_points(self) -> int:
        return max(self.bands.values())


FACTORS = (
    FactorRule(
        "debt_service_coverage",
        "3.1",
        _debt_cover,
        ("operating_income", "annual_debt_service"),
        {"1.50": 25, "1.25": 18, "1.00": 8},
    ),
    FactorRule(
        "inflows_to_request",
        "3.2",
        _inflows,
        ("monthly_inflows", "requested_amount"),
        {"1.00": 20, "0.50": 14, "0.25": 7},
    ),
    FactorRule(
        "current_ratio",
        "3.3",
        _current_ratio,
        ("current_assets", "current_liabilities"),
        {"2.00": 15, "1.50": 12, "1.00": 6},
    ),
    FactorRule(
        "years_trading",
        "3.4",
        _years_trading,
        ("registration_date",),
        {"5": 15, "3": 10, "1": 5},
    ),
    FactorRule(
        "cash_margin",
        "3.5",
        _margin,
        ("cash_margin", "requested_amount"),
        {"0.30": 15, "0.20": 10, "0.10": 5},
    ),
    FactorRule(
        "currency_exposure",
        "3.6",
        _exposure,
        ("monthly_inflows", "requested_amount"),
        {"1.00": 10, "0.50": 6, "0.25": 3},
    ),
)


def _fields(rule: FactorRule, facts: CreditFacts) -> tuple[str, ...]:
    """The facts a rule reads, with each statement month as its own field."""
    months = tuple(f"monthly_inflows[{i}]" for i in range(len(facts.monthly_inflows)))
    if "monthly_inflows" in rule.reads and months:
        return months + tuple(name for name in rule.reads if name != "monthly_inflows")
    return rule.reads


def _grade(
    rule: FactorRule, facts: CreditFacts, problems: Mapping[str, str], rates: Rates, on: date
) -> Factor:
    """One factor's number and points, or no points and why it can't be measured."""
    name, clause, most, fields = rule.name, rule.clause, rule.max_points, _fields(rule, facts)
    why_not = [why for field, why in problems.items() if field.partition("[")[0] in rule.reads]
    if why_not:
        return Factor(name, None, 0, most, clause, " ".join(dict.fromkeys(why_not)), fields)
    value, reason = rule.measure(rates, on, *(getattr(facts, name) for name in rule.reads))
    earned = [points for least, points in rule.bands.items() if value >= Decimal(least)]
    return Factor(name, value, max(earned, default=0), most, clause, reason, fields)


def score(
    application_id: str, facts: CreditFacts, reference: ReferenceData, on: date
) -> ScoreResult:
    """Apply the whole policy to one application, as of one day."""
    problems = _find_problems(facts, reference.rates, on)
    blanks: dict[str, Any] = {name: None for name in NEEDED if name in problems}
    usable = replace(facts, **blanks)
    stops = tuple(stop for rule in HARD_STOPS if (stop := rule(usable, reference)))
    factors = tuple(_grade(rule, usable, problems, reference.rates, on) for rule in FACTORS)
    total = sum(factor.points for factor in factors)
    # Clause 4.5: a blank isn't weakness, so decline only if full points on the blanks can't help.
    at_best = total + sum(factor.max_points for factor in factors if factor.value is None)
    if at_best < DECLINE_BELOW or any(stop.outcome is Outcome.DECLINE for stop in stops):
        outcome = Outcome.DECLINE
    elif total < FUND_FROM or stops or problems:
        outcome = Outcome.REFER
    else:
        outcome = Outcome.FUND
    missing = tuple(problems)
    return ScoreResult(
        application_id, outcome, total, stops, factors, missing, SCORECARD_VERSION, on
    )
