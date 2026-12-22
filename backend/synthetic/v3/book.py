"""The book: one application per invented company, and whether each loan was repaid.

Only + - * / touch the drawn numbers, so every machine gets the same bytes: exp, log and Python's
gauss() can differ in the last digit from one maths library to the next.
"""

import random
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from synthetic.v3.loan import Facts, Goods, Loan, Money
from synthetic.v3.names import BANKS, BOOK_WORDS, CITIES, HELD_OUT_WORDS, TRADES, Trade, supplier

BOOK_SEED, HELD_OUT_SEED = 31, 47
BOOK_SIZE, HELD_OUT_POOL = 1500, 400
TZS_PER_USD = 2600  # one invented rate for the whole dataset
START, MOST = 0.01, 0.95  # the chance of default before any part is added, and the ceiling
CURRENCY, SHOCK, SHOCK_RATE = 0.08, 0.50, 0.04
RAMPS = {  # part -> (what it adds at worst, where it starts adding, where it is at its worst)
    "debt_cover": (0.25, 1.25, 0.25),
    "loan_size": (0.26, 2.0, 4.0),
    "low_balance": (0.20, 0.2, -0.2),
}


def outcome_rule() -> list[str]:
    """The rule in words, with the numbers the code uses."""
    adds = "adds nothing at {1:g}, rising in a straight line to {0:.0%} at {2:g}"
    return [
        f"Every loan starts at a {START:.0%} chance of default. The parts add up, to {MOST:.0%} "
        "at most.",
        "debt_cover: operating income over annual debt service, "
        + adds.format(*RAMPS["debt_cover"]),
        "loan_size: the request in average months of bank inflow, "
        + adds.format(*RAMPS["loan_size"]),
        "low_balance: the lowest month-end balance in average months of outflow, "
        + adds.format(*RAMPS["low_balance"]),
        f"currency: a USD loan to a company whose account is in TZS adds {CURRENCY:.0%}",
        f"shock: {SHOCK_RATE:.0%} of companies are hit by something no paper shows, like a lost "
        f"shipment, which adds {SHOCK:.0%}",
        "A random draw against that chance decides, so a safe loan can still fail.",
    ]


@dataclass(frozen=True)
class Application:
    loan: Loan
    parts: dict[str, float]  # what added to the chance of default, by name
    defaulted: bool


def chance(parts: Mapping[str, float]) -> float:
    return min(START + sum(parts.values()), MOST)


def _clip(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


def _spread(rng: random.Random) -> float:
    """-1 to 1, most often near 0."""
    return rng.random() - rng.random()


def _round(value: float, step: str) -> Decimal:
    return (round(value / float(step)) * Decimal(step)).quantize(Decimal("0.01"))


def _goods(
    rng: random.Random, trade: Trade, total: Decimal, rate: int, step: str
) -> tuple[Goods, ...]:
    """Lines that add up to the total exactly; packing is whatever the goods leave over."""
    lines, left = [], total
    kinds = rng.sample(trade.goods, rng.randint(2, 3))
    for index, (text, usd) in enumerate(kinds):
        price = _round(usd * rng.uniform(0.85, 1.15) * rate, step)
        share = 0.98 if index == len(kinds) - 1 else rng.uniform(0.3, 0.6)
        if quantity := int(float(left) * share / float(price)):
            lines.append(Goods(text, quantity, price))
            left -= lines[-1].amount
    return (*lines, Goods("Packing and handling", 1, left))


def _month_shape(rng: random.Random, health: float, peak: int, first_month: int) -> list[float]:
    """Each month against the average: a trend, a season, ordinary noise, sometimes a bad month."""
    growth = 0.25 * health + 0.2 * _spread(rng)
    season, noise = rng.uniform(0.04, 0.22), rng.uniform(0.05, 0.2)
    bad = rng.randrange(12) if rng.random() < 0.35 else None
    shape = []
    for index in range(12):
        away = abs((first_month - 1 + index) % 12 + 1 - peak)
        busy = 1 - min(away, 12 - away) / 3
        level = (1 + growth * (index - 5.5) / 11) * (1 + season * busy) * (1 + noise * _spread(rng))
        shape.append(level * (rng.uniform(0.35, 0.7) if index == bad else 1))
    return shape


def _loan(rng: random.Random, application_id: str, serial: int, word: str) -> Loan:
    trade = rng.choice(TRADES)
    account = "TZS" if rng.random() < 0.62 else "USD"
    borrows = "TZS" if account == "TZS" and rng.random() < 0.5 else "USD"
    rate, loan_rate = (TZS_PER_USD if c == "TZS" else 1 for c in (account, borrows))
    fine, coarse = ("1", "10000") if account == "TZS" else ("0.01", "10")
    applied_on = date(2025, 1, 6) + timedelta(days=rng.randrange(500))

    health = _spread(rng)  # shared by the ratios below, and never written anywhere
    u = rng.random()
    revenue = (150_000 + 2_300_000 * u * u * u) * rng.uniform(0.8, 1.2) * rate
    margin = 0.1 + 0.1 * health + 0.08 * _spread(rng)
    debt = max(0.05 - 0.02 * health + 0.035 * _spread(rng), 0.012)
    assets = revenue * rng.uniform(0.2, 0.45)
    current_ratio = max(1.4 + 0.45 * health + 0.55 * _spread(rng), 0.45)

    average = revenue / 12 * rng.uniform(0.7, 1.05)  # not every sale is banked here
    shape = _month_shape(rng, health, trade.peak, applied_on.month)
    kept = _clip(0.6 * (margin - debt) + 0.03 * _spread(rng), -0.06, 0.08)
    mean = sum(shape) / 12
    inflows = tuple(Money(_round(average * month, fine), account) for month in shape)
    outflows = tuple(
        # half of what goes out is fixed (rent, wages, debt), so a bad month eats the balance
        _round(average * (1 - kept) * (mean + month) / 2 * (1 + 0.12 * _spread(rng)), fine)
        for month in shape
    )
    u = rng.random()
    opening = _round(average * (0.12 + 0.2 * (health + 1) + 0.8 * u * u), fine)

    u = rng.random()
    step = "100000" if borrows == "TZS" else "100"
    months = rng.uniform(0.2, 0.9) + 3.6 * u * u * u
    wanted = max(average / rate * months, 2500) * loan_rate
    requested = _round(wanted, step)
    u = rng.random()
    if u < 0.04:  # asks for more than the invoice
        invoice = min(_round(wanted / rng.uniform(1.04, 1.3), step), requested - Decimal(step))
    elif u < 0.3:  # finances part of the invoice
        invoice = max(_round(wanted / rng.choice((0.8, 0.85, 0.9, 0.95)), step), requested)
    else:
        invoice = requested
    u = rng.random()
    age = timedelta(days=int(365 * (1.1 + 24 * u * u)))
    seller, country = supplier(rng, trade, sanctioned=rng.random() < 0.02)
    number = 10_000 + serial * 7919 % 90_000  # 7919 is prime, so no two companies share a number
    facts = Facts(
        applicant_name=f"{word} {trade.company} (synthetic)",
        tax_id=None
        if rng.random() < 0.03
        else f"SYN-TIN-{rng.randint(100, 999)}-{rng.randint(100, 999)}-Q",
        registration_number=f"SYN-REG-{number}-Z",
        supplier_name=seller,
        supplier_country=country,
        invoice_total=Money(invoice, borrows),
        requested_amount=Money(requested, borrows),
        registration_date=applied_on - age,
        monthly_inflows=inflows,
        operating_income=Money(_round(revenue * margin, coarse), account),
        annual_debt_service=Money(_round(revenue * debt, coarse), account),
        current_assets=Money(_round(assets, coarse), account),
        current_liabilities=Money(_round(assets / current_ratio, coarse), account),
        cash_margin=Money(
            (requested * rng.choice((5, 10, 10, 15, 15, 20, 20, 25, 30)) / 100).quantize(
                Decimal("0.01")
            ),
            borrows,
        ),
        facility_type=rng.choice(("Letter of credit", "Import loan")),
        tenor_days=rng.choice((30, 60, 90, 90, 120, 180)),
        incoterm=rng.choice(("FOB", "CIF", "CFR")),
    )
    return Loan(
        id=application_id,
        applied_on=applied_on,
        invoiced_on=applied_on - timedelta(days=rng.randint(3, 30)),
        facts=facts,
        address=f"Plot {rng.randint(1, 400)}, Block {rng.choice('ABCDEFGHJK')}, "
        f"{rng.choice(CITIES)}",
        bank=rng.choice(BANKS),
        invoice_number=f"SYN-PI-{rng.randint(1000, 9999)}",
        account_number=f"SYN-ACC-{number}{rng.randint(100, 999)}",
        goods=_goods(rng, trade, invoice, loan_rate, "500" if borrows == "TZS" else "0.5"),
        revenue=_round(revenue, coarse),
        opening_balance=opening,
        outflows=outflows,
    )


def usd(value: Money) -> float:
    return float(value.amount) / (TZS_PER_USD if value.currency == "TZS" else 1)


def debt_cover(loan: Loan) -> float:
    return usd(loan.facts.operating_income) / usd(loan.facts.annual_debt_service)


def loan_in_months(loan: Loan) -> float:
    """The request, in average months of bank inflow."""
    inflows = loan.facts.monthly_inflows
    return usd(loan.facts.requested_amount) / (sum(map(usd, inflows)) / len(inflows))


def low_balance(loan: Loan) -> float:
    """The lowest month-end balance, in average months of outflow. Printed, but not a CreditFact."""
    return float(min(loan.closing_balances)) * len(loan.outflows) / float(sum(loan.outflows))


def usd_on_tzs(loan: Loan) -> bool:
    return loan.facts.requested_amount.currency == "USD" and loan.account_currency == "TZS"


def _parts(loan: Loan, *, shock: bool) -> dict[str, float]:
    """What adds to this loan's chance of default. outcome_rule() says it in words."""
    measured = {
        "debt_cover": debt_cover(loan),
        "loan_size": loan_in_months(loan),
        "low_balance": low_balance(loan),
    }
    parts = {
        name: most * _clip((safe - measured[name]) / (safe - worst), 0, 1)
        for name, (most, safe, worst) in RAMPS.items()
    }
    parts["currency"] = CURRENCY if usd_on_tzs(loan) else 0.0
    parts["shock"] = SHOCK if shock else 0.0
    return parts


def draw(seed: int, count: int) -> Iterator[Application]:
    """The same company for the same seed and position, however many are drawn."""
    held_out = seed == HELD_OUT_SEED
    words = list(HELD_OUT_WORDS if held_out else BOOK_WORDS)
    if count > len(words):
        raise ValueError(f"only {len(words)} company names for seed {seed}")
    random.Random(seed).shuffle(words)  # noqa: S311 - reproducible data, no security use
    for index in range(count):
        rng = random.Random(f"{seed}:{index}")  # noqa: S311
        serial = index + 1 + (5000 if held_out else 0)
        loan = _loan(rng, f"app-{seed}-{index + 1:04d}", serial, words[index])
        parts = _parts(loan, shock=rng.random() < SHOCK_RATE)
        yield Application(loan, parts, defaulted=rng.random() < chance(parts))
