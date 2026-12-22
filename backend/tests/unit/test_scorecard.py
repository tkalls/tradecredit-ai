"""The scorecard: both sides of every threshold, every hard stop, and nothing that can crash it."""

import random
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.domain.facts import CreditFacts, Money
from app.domain.score import Factor, Outcome, ScoreResult
from app.domain.scorecard import FACTORS, SCORECARD_VERSION, ReferenceData, score

TODAY = date(2026, 12, 22)
REFERENCE = ReferenceData(
    sanctioned=frozenset({"Qzarvia-9", "Drovanqi Metals Export Co (synthetic)"}),
    rates={"USD": Decimal(1), "TZS": Decimal(2500)},
)


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def tzs(amount: str) -> Money:
    return Money(Decimal(amount), "TZS")


STRONG = CreditFacts(  # full points on every factor
    applicant_name="Kesimvu Hardware Imports Ltd (synthetic)",
    tax_id="SYN-TIN-418-227-Q",
    registration_number="SYN-REG-40718-Z",
    supplier_name="Lindqvale Tools Export Co (synthetic)",
    supplier_country="Norvania (synthetic)",
    invoice_total=usd("20000"),
    requested_amount=usd("20000"),
    registration_date=date(2016, 5, 12),
    monthly_inflows=(usd("20000"),) * 12,
    operating_income=usd("40000"),
    annual_debt_service=usd("20000"),
    current_assets=usd("40000"),
    current_liabilities=usd("20000"),
    cash_margin=usd("6000"),
)


def scored(facts: CreditFacts = STRONG, **changes: Any) -> ScoreResult:
    return score("app-1", replace(facts, **changes), REFERENCE, TODAY)


def factor(result: ScoreResult, name: str) -> Factor:
    return next(factor for factor in result.factors if factor.name == name)


def stops(result: ScoreResult) -> list[str]:
    return [stop.rule for stop in result.hard_stops]


def test_a_strong_application_is_funded_with_full_points() -> None:
    result = scored()

    assert (result.outcome, result.score) == (Outcome.FUND, 100)
    assert (result.hard_stops, result.missing) == ((), ())
    assert [(f.name, f.max_points) for f in result.factors] == [
        ("debt_service_coverage", 25),
        ("inflows_to_request", 20),
        ("current_ratio", 15),
        ("years_trading", 15),
        ("cash_margin", 15),
        ("currency_exposure", 10),
    ]
    assert (result.version, result.scored_on) == (SCORECARD_VERSION, TODAY)


# A loan of USD 36,000 against TZS income: three months of 24,000 leave 50% room, 16,000 leave 25%.
EXPOSED = {"requested_amount": usd("36000"), "invoice_total": usd("36000")}


@pytest.mark.parametrize(
    ("name", "changes", "points"),
    [
        ("debt_service_coverage", {"operating_income": usd("30000")}, 25),
        ("debt_service_coverage", {"operating_income": usd("29999.99")}, 18),
        ("debt_service_coverage", {"operating_income": usd("25000")}, 18),
        ("debt_service_coverage", {"operating_income": usd("24999.99")}, 8),
        ("debt_service_coverage", {"operating_income": usd("20000")}, 8),
        ("debt_service_coverage", {"operating_income": usd("19999.99")}, 0),
        ("inflows_to_request", {"monthly_inflows": (usd("20000"),) * 12}, 20),
        ("inflows_to_request", {"monthly_inflows": (usd("19999.99"),) * 12}, 14),
        ("inflows_to_request", {"monthly_inflows": (usd("10000"),) * 12}, 14),
        ("inflows_to_request", {"monthly_inflows": (usd("9999.99"),) * 12}, 7),
        ("inflows_to_request", {"monthly_inflows": (usd("5000"),) * 12}, 7),
        ("inflows_to_request", {"monthly_inflows": (usd("4999.99"),) * 12}, 0),
        ("current_ratio", {"current_assets": usd("40000")}, 15),
        ("current_ratio", {"current_assets": usd("39999.99")}, 12),
        ("current_ratio", {"current_assets": usd("30000")}, 12),
        ("current_ratio", {"current_assets": usd("29999.99")}, 6),
        ("current_ratio", {"current_assets": usd("20000")}, 6),
        ("current_ratio", {"current_assets": usd("19999.99")}, 0),
        ("years_trading", {"registration_date": date(2021, 12, 22)}, 15),
        ("years_trading", {"registration_date": date(2021, 12, 23)}, 10),
        ("years_trading", {"registration_date": date(2023, 12, 22)}, 10),
        ("years_trading", {"registration_date": date(2023, 12, 23)}, 5),
        ("years_trading", {"registration_date": date(2025, 12, 22)}, 5),
        ("years_trading", {"registration_date": date(2025, 12, 23)}, 0),
        ("cash_margin", {"cash_margin": usd("6000")}, 15),
        ("cash_margin", {"cash_margin": usd("5999.99")}, 10),
        ("cash_margin", {"cash_margin": usd("4000")}, 10),
        ("cash_margin", {"cash_margin": usd("3999.99")}, 5),
        ("cash_margin", {"cash_margin": usd("2000")}, 5),
        ("cash_margin", {"cash_margin": usd("1999.99")}, 0),
        ("currency_exposure", {**EXPOSED, "monthly_inflows": (usd("1"),) * 12}, 10),
        ("currency_exposure", {**EXPOSED, "monthly_inflows": (tzs("60000000"),) * 12}, 6),
        ("currency_exposure", {**EXPOSED, "monthly_inflows": (tzs("59999900"),) * 12}, 3),
        ("currency_exposure", {**EXPOSED, "monthly_inflows": (tzs("40000000"),) * 12}, 3),
        ("currency_exposure", {**EXPOSED, "monthly_inflows": (tzs("39999900"),) * 12}, 0),
    ],
)
def test_points_change_exactly_at_the_threshold(
    name: str, changes: dict[str, Any], points: int
) -> None:
    assert factor(scored(**changes), name).points == points


# Each set of facts adds up to the total beside it, one point either side of a band's edge.
@pytest.mark.parametrize(
    ("total", "outcome", "changes"),
    [
        (
            70,
            Outcome.FUND,
            {"cash_margin": usd("2000"), "monthly_inflows": (usd("1"),) * 12},
        ),
        (
            69,
            Outcome.REFER,
            {
                "operating_income": usd("25000"),
                "monthly_inflows": (usd("10000"),) * 12,
                "current_assets": usd("30000"),
                "cash_margin": usd("0"),
            },
        ),
        (
            45,
            Outcome.REFER,
            {
                "monthly_inflows": (tzs("1"),) * 12,
                "cash_margin": usd("0"),
                "registration_date": date(2025, 1, 1),
            },
        ),
        (
            44,
            Outcome.DECLINE,
            {
                "operating_income": usd("20000"),
                "current_assets": usd("20000"),
                "cash_margin": usd("0"),
                "registration_date": date(2026, 12, 1),
            },
        ),
    ],
)
def test_the_outcome_changes_exactly_at_the_band(
    total: int, outcome: Outcome, changes: dict[str, Any]
) -> None:
    result = scored(**changes)

    assert (result.score, result.outcome, result.hard_stops) == (total, outcome, ())


@pytest.mark.parametrize("blank", [None, "", " - "])
@pytest.mark.parametrize("field", ["tax_id", "registration_number"])
def test_no_identity_goes_to_an_officer(field: str, blank: str | None) -> None:
    result = scored(STRONG, **{field: blank})

    assert (stops(result), result.outcome) == (["missing_kyc"], Outcome.REFER)
    assert result.hard_stops[0].fields == (field,), "only the one that's missing"


@pytest.mark.parametrize(
    ("changes", "fields"),
    [
        ({"supplier_country": "Qzarvia-9"}, ("supplier_country",)),
        ({"supplier_country": " QZARVIA 9 (Synthetic)"}, ("supplier_country",)),
        ({"supplier_name": "drovanqi metals, export co."}, ("supplier_name",)),
        ({"supplier_name": None, "supplier_country": "Qzarvia-9"}, ("supplier_country",)),
    ],
    ids=["as listed", "spelled loosely", "the supplier itself", "with the other field blank"],
)
def test_a_sanctioned_supplier_is_declined(changes: dict[str, Any], fields: tuple[str]) -> None:
    result = scored(**changes)

    assert (stops(result), result.outcome) == (["sanctioned_supplier"], Outcome.DECLINE)
    assert result.hard_stops[0].fields == fields
    assert result.score == 100, "the points still show; they just don't matter"


def test_a_name_that_only_resembles_a_listed_one_is_not_stopped() -> None:
    assert stops(scored(supplier_country="Qzarvia-90", supplier_name="Synthetic Fibres Ltd")) == []


def test_a_request_above_the_invoice_or_in_another_currency_goes_to_an_officer() -> None:
    above = scored(invoice_total=usd("19999.99"))
    other_currency = scored(invoice_total=tzs("90000000"))

    assert stops(scored(invoice_total=usd("20000"))) == [], "equal is fine"
    assert (stops(above), above.outcome) == (["request_above_invoice"], Outcome.REFER)
    assert (
        above.hard_stops[0].reason
        == "The form asks for USD 20,000.00 but the invoice is for USD 19,999.99."
    )
    assert stops(other_currency) == ["request_above_invoice"], "though it converts to more"


def test_debt_cover_below_one_blocks_a_fund_whatever_the_total() -> None:
    result = scored(operating_income=usd("19999.99"))

    assert result.score == 75, "enough points for a Fund"
    assert (stops(result), result.outcome) == (["debt_not_covered"], Outcome.REFER)
    assert stops(scored(operating_income=usd("20000"))) == [], "exactly 1.00 covers it"


def test_every_hard_stop_is_reported_and_the_strictest_wins() -> None:
    result = scored(
        tax_id=None,
        supplier_country="Qzarvia-9",
        invoice_total=usd("1"),
        operating_income=usd("1"),
    )

    assert stops(result) == [
        "missing_kyc",
        "sanctioned_supplier",
        "request_above_invoice",
        "debt_not_covered",
    ]
    assert result.outcome is Outcome.DECLINE


WEAK: dict[str, Any] = {  # 38 points with debt just covered
    "operating_income": usd("20000"),
    "current_assets": usd("0"),
    "cash_margin": usd("0"),
    "registration_date": date(2026, 12, 1),
}


def test_a_hard_stop_never_softens_a_decline() -> None:
    result = scored(**WEAK, tax_id=None)

    assert (stops(result), result.outcome) == (["missing_kyc"], Outcome.DECLINE)


@pytest.mark.parametrize(
    ("field", "unscored"),
    [
        ("supplier_name", []),
        ("supplier_country", []),
        ("invoice_total", []),
        ("requested_amount", ["inflows_to_request", "cash_margin", "currency_exposure"]),
        ("registration_date", ["years_trading"]),
        ("operating_income", ["debt_service_coverage"]),
        ("annual_debt_service", ["debt_service_coverage"]),
        ("current_assets", ["current_ratio"]),
        ("current_liabilities", ["current_ratio"]),
        ("cash_margin", ["cash_margin"]),
    ],
)
def test_a_missing_fact_scores_nothing_and_cannot_fund(field: str, unscored: list[str]) -> None:
    result = scored(STRONG, **{field: None})

    assert (result.missing, result.outcome) == ((field,), Outcome.REFER)
    assert [f.name for f in result.factors if f.value is None] == unscored
    assert all(f.reason.startswith("The pack doesn't state") for f in result.factors if not f.value)


@pytest.mark.parametrize(
    ("changes", "missing", "why"),
    [
        (
            {"annual_debt_service": usd("0")},
            "annual_debt_service",
            "The annual debt payments figure is USD 0.00, so there is nothing to measure against.",
        ),
        (
            {"annual_debt_service": usd("-20000")},
            "annual_debt_service",
            "The annual debt payments figure is USD -20,000.00, so there is nothing to measure "
            "against.",
        ),
        (
            {"current_liabilities": usd("0")},
            "current_liabilities",
            "The current liabilities figure is USD 0.00, so there is nothing to measure against.",
        ),
        (
            {"requested_amount": usd("0")},
            "requested_amount",
            "The amount requested figure is USD 0.00, so there is nothing to measure against.",
        ),
        (
            {"registration_date": date(2026, 12, 23)},
            "registration_date",
            "The registration date is 23 Dec 2026, which hasn't happened yet.",
        ),
        (
            {"operating_income": Money(Decimal(40000), "XXX")},
            "operating_income",
            "There is no exchange rate for XXX.",
        ),
        (
            {"current_assets": usd("1E+400")},
            "current_assets",
            "The current assets figure isn't a believable amount.",
        ),
        (
            {"cash_margin": usd("NaN")},
            "cash_margin",
            "The cash margin figure isn't a believable amount.",
        ),
        (
            {"monthly_inflows": ()},
            "monthly_inflows",
            "The bank statement shows 0 months and the scorecard needs 6.",
        ),
        (
            {"monthly_inflows": (usd("20000"),) * 5},
            "monthly_inflows",
            "The bank statement shows 5 months and the scorecard needs 6.",
        ),
        (
            {"monthly_inflows": (usd("20000"), None, *(usd("20000"),) * 10)},
            "monthly_inflows[1]",
            "The pack doesn't state the bank inflow for month 2.",
        ),
    ],
)
def test_a_fact_that_cannot_be_right_counts_as_missing_and_says_why(
    changes: dict[str, Any], missing: str, why: str
) -> None:
    result = scored(**changes)

    assert (result.missing, result.outcome) == ((missing,), Outcome.REFER)
    assert why in [f.reason for f in result.factors if f.value is None]


def test_today_and_six_months_are_enough() -> None:
    assert scored(registration_date=TODAY, monthly_inflows=(usd("20000"),) * 6).missing == ()


def test_one_missing_rate_is_said_once() -> None:
    result = scored(monthly_inflows=(Money(Decimal(1), "XXX"),) * 12)

    assert factor(result, "inflows_to_request").reason == "There is no exchange rate for XXX."
    assert len(result.missing) == 12, "every month it touches is still named"


def test_missing_facts_alone_never_decline() -> None:
    assert scored(CreditFacts()).outcome is Outcome.REFER, "an empty pack is incomplete, not weak"
    assert scored(**WEAK).outcome is Outcome.DECLINE
    assert scored(**WEAK | {"current_assets": None}).outcome is Outcome.REFER, (
        "38 points, and the missing 15 could have lifted it over 45"
    )
    hopeless = WEAK | {"monthly_inflows": (usd("1"),) * 12, "current_assets": None}
    assert scored(**hopeless).outcome is Outcome.DECLINE, "18 points, 33 at the very best"


def test_an_operating_loss_earns_nothing_and_is_named() -> None:
    cover = factor(scored(operating_income=usd("-4000")), "debt_service_coverage")

    assert (cover.value, cover.points) == (Decimal("-0.20"), 0)
    assert cover.reason == (
        "Operating income is USD -4,000.00, a loss, so it covers no debt payments."
    )


def test_mixed_currencies_convert_at_the_rate_sheet() -> None:
    result = scored(
        operating_income=tzs("75000000"),  # USD 30,000
        monthly_inflows=(usd("20000"),) * 11 + (tzs("50000000"),),
    )

    assert factor(result, "debt_service_coverage").value == Decimal("1.50")
    assert factor(result, "inflows_to_request").value == Decimal("1.00")
    exposure = factor(result, "currency_exposure")
    assert (exposure.value, exposure.points) == (Decimal("0.66"), 6), "one TZS month exposes it"
    assert result.score == 96


def test_the_reasons_read_like_a_credit_officer() -> None:
    assert [(str(f.value), f.reason) for f in scored().factors] == [
        ("2.00", "Operating income covers the year's debt payments 2.00 times."),
        ("1.00", "An average month brings in USD 20,000.00, 100% of the amount requested."),
        ("2.00", "Current assets cover current liabilities 2.00 times."),
        ("10.5", "The business was registered 10.5 years ago, on 12 May 2016."),
        ("0.30", "The applicant puts in USD 6,000.00, 30% of the amount requested."),
        ("1.00", "The loan and the bank inflows are both in USD."),
    ]


@pytest.mark.parametrize(
    ("month", "value", "ending"),
    [
        ("25000000", "0.33", "inflows still cover it if TZS falls by up to 33%."),
        ("16666700", "0.00", "inflows still cover it if TZS falls by up to 0%."),
        ("16666600", "0.00", "inflows don't cover it even at today's rate."),
        ("0", "0.00", "inflows don't cover it even at today's rate."),
    ],
)
def test_a_loan_in_a_currency_the_business_does_not_earn(
    month: str, value: str, ending: str
) -> None:
    exposure = factor(scored(monthly_inflows=(tzs(month),) * 12), "currency_exposure")

    assert str(exposure.value) == value
    assert exposure.reason == (
        f"The loan is in USD but inflows came in TZS. Three months of {ending}"
    )


def test_a_factor_points_at_every_fact_it_read() -> None:
    result = scored(monthly_inflows=(usd("20000"),) * 6)

    months = tuple(f"monthly_inflows[{i}]" for i in range(6))
    assert factor(result, "inflows_to_request").fields == (*months, "requested_amount")
    assert factor(result, "years_trading").fields == ("registration_date",)


AMOUNTS = (
    "0",
    "-1",
    "0.001",
    "1E-999999",
    "9E+14",
    "1E+15",
    "1E+999999",
    "-1E+400",
    "NaN",
    "Infinity",
)


def random_money(rng: random.Random) -> Money | None:
    if rng.random() < 0.05:
        return None
    currency = "XXX" if rng.random() < 0.03 else rng.choice(("USD", "USD", "TZS"))
    if rng.random() < 0.1:
        return Money(Decimal(rng.choice(AMOUNTS)), currency)
    amount = Decimal(rng.randint(-200_000, 5_000_000)) / 100
    return Money(amount * REFERENCE.rates.get(currency, 1), currency)


def random_facts(rng: random.Random) -> CreditFacts:
    return CreditFacts(
        tax_id=rng.choice(("SYN-TIN-1", "SYN-TIN-1", "SYN-TIN-1", "", None)),
        registration_number="SYN-REG-1",
        supplier_name=rng.choice(("Lindqvale Tools", "Lindqvale Tools", "()", None)),
        supplier_country=rng.choice(("Norvania", "Norvania", "Norvania", "Qzarvia-9", None)),
        invoice_total=random_money(rng),
        requested_amount=random_money(rng),
        registration_date=rng.choice(
            (TODAY - timedelta(days=rng.randint(-30, 4000)), date.min, date.max, None)
        ),
        monthly_inflows=tuple(random_money(rng) for _ in range(rng.choice((0, 5, 6, 12, 36)))),
        operating_income=random_money(rng),
        annual_debt_service=random_money(rng),
        current_assets=random_money(rng),
        current_liabilities=random_money(rng),
        cash_margin=random_money(rng),
    )


def test_no_facts_can_crash_it_or_get_an_impossible_answer() -> None:
    rng = random.Random(20261222)  # noqa: S311 (test data, not security)
    seen = set()
    for _ in range(5000):
        facts = random_facts(rng)
        result = scored(facts)
        seen.add(result.outcome)
        assert 0 <= result.score <= 100 and result.score == sum(f.points for f in result.factors)
        assert not (result.outcome is Outcome.FUND and (result.missing or result.hard_stops)), facts
        assert not (result.outcome is Outcome.FUND and result.score < 70), facts
        assert scored(facts) == result, "same facts, same day, same answer"
    assert seen == set(Outcome), "the loop reached Fund, Refer and Decline"


def plausible(rng: random.Random) -> CreditFacts:
    """Facts with nothing missing, spread across every band."""
    currency = rng.choice(("USD", "TZS"))

    def money(low: int, high: int) -> Money:
        amount = Decimal(rng.randint(low * 100, high * 100)) / 100
        return Money(amount * REFERENCE.rates[currency], currency)

    return replace(
        STRONG,
        requested_amount=usd(str(rng.randint(5_000, 60_000))),
        registration_date=TODAY - timedelta(days=rng.randint(30, 3000)),
        monthly_inflows=tuple(money(0, 40_000) for _ in range(12)),
        operating_income=money(-5_000, 40_000),
        annual_debt_service=money(1_000, 30_000),
        current_assets=money(0, 60_000),
        current_liabilities=money(1_000, 40_000),
        cash_margin=money(0, 20_000),
    )


def test_improving_one_fact_never_lowers_a_factor() -> None:
    rng = random.Random(7)  # noqa: S311 (test data, not security)

    def scale(money: Money | None, factor: Decimal) -> Money:
        assert money is not None
        return Money(money.amount * factor, money.currency)

    for _ in range(1500):
        facts = plausible(rng)
        before = scored(facts)
        more, less = 1 + Decimal(rng.randint(1, 100)) / 100, Decimal(rng.randint(1, 99)) / 100
        month, months = rng.randrange(12), list(facts.monthly_inflows)
        months[month] = scale(months[month], more)
        assert facts.operating_income and facts.registration_date
        better: list[dict[str, Any]] = [
            {
                "operating_income": Money(
                    facts.operating_income.amount + rng.randint(1, 10**7),
                    facts.operating_income.currency,
                )
            },
            {"annual_debt_service": scale(facts.annual_debt_service, less)},
            {"monthly_inflows": tuple(months)},
            {"requested_amount": scale(facts.requested_amount, less)},
            {"current_assets": scale(facts.current_assets, more)},
            {"current_liabilities": scale(facts.current_liabilities, less)},
            {"cash_margin": scale(facts.cash_margin, more)},
            {"registration_date": facts.registration_date - timedelta(days=rng.randint(1, 900))},
        ]
        for change in better:
            after = scored(facts, **change)
            for old, new in zip(before.factors, after.factors, strict=True):
                assert new.points >= old.points, (list(change), old, new)


def test_the_points_add_up_to_100() -> None:
    assert sum(rule.max_points for rule in FACTORS) == 100
