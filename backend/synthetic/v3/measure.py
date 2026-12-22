"""Can the book test a decision? How often loans fail, and how much each fact gives away alone."""

from collections.abc import Callable, Mapping, Sequence

from synthetic.pdf_packs import SANCTIONED
from synthetic.v3.book import (
    Application,
    chance,
    debt_cover,
    loan_in_months,
    low_balance,
    usd,
    usd_on_tzs,
)
from synthetic.v3.loan import Loan
from synthetic.v3.names import SANCTIONED_SUPPLIERS

type Measure = Callable[[Loan], float]


def _average_inflow(loan: Loan) -> float:
    return sum(map(usd, loan.facts.monthly_inflows)) / len(loan.facts.monthly_inflows)


def current_ratio(loan: Loan) -> float:
    return usd(loan.facts.current_assets) / usd(loan.facts.current_liabilities)


def years_trading(loan: Loan) -> float:
    return (loan.applied_on - loan.facts.registration_date).days / 365.25


def above_invoice(loan: Loan) -> bool:
    return loan.facts.requested_amount.amount > loan.facts.invoice_total.amount


def sanctioned_country(loan: Loan) -> bool:
    return loan.facts.supplier_country in SANCTIONED


def sanctioned_supplier(loan: Loan) -> bool:
    return loan.facts.supplier_name in SANCTIONED_SUPPLIERS


FACTS: Mapping[str, Measure] = {  # money in USD at the dataset's one rate; names and ids left out
    "tax_id (missing)": lambda loan: loan.facts.tax_id is None,
    "supplier_name (sanctioned)": sanctioned_supplier,
    "supplier_country (sanctioned)": sanctioned_country,
    "invoice_total": lambda loan: usd(loan.facts.invoice_total),
    "requested_amount": lambda loan: usd(loan.facts.requested_amount),
    "registration_date (years trading)": years_trading,
    "monthly_inflows (average)": _average_inflow,
    "monthly_inflows (lowest)": lambda loan: min(map(usd, loan.facts.monthly_inflows)),
    "operating_income": lambda loan: usd(loan.facts.operating_income),
    "annual_debt_service": lambda loan: usd(loan.facts.annual_debt_service),
    "current_assets": lambda loan: usd(loan.facts.current_assets),
    "current_liabilities": lambda loan: usd(loan.facts.current_liabilities),
    "cash_margin": lambda loan: usd(loan.facts.cash_margin),
    "facility_type (letter of credit)": lambda loan: loan.facts.facility_type != "Import loan",
    "tenor_days": lambda loan: loan.facts.tenor_days,
    "incoterm (FOB)": lambda loan: loan.facts.incoterm == "FOB",
}
RATIOS: Mapping[str, Measure] = {
    "debt cover": debt_cover,
    "loan in months of inflow": loan_in_months,
    "current ratio": current_ratio,
    "cash margin share": lambda loan: (
        usd(loan.facts.cash_margin) / usd(loan.facts.requested_amount)
    ),
    "USD loan on a TZS account": usd_on_tzs,
    "request above the invoice": above_invoice,
    "lowest month-end balance (printed, not extracted)": low_balance,
}


def auc(values: Sequence[float], failed: Sequence[bool]) -> float:
    """How often the value ranks a failed loan apart from a repaid one: 0.5 is a coin toss.

    Which direction is the bad one doesn't matter, so this never goes below 0.5.
    """
    ranked = sorted(zip(values, failed, strict=True))
    bad = sum(failed)
    if not 0 < bad < len(ranked):
        raise ValueError("needs both failed and repaid loans")
    ranks, start = 0.0, 0
    while start < len(ranked):
        end = start
        while end < len(ranked) and ranked[end][0] == ranked[start][0]:
            end += 1
        ranks += sum(was_bad for _, was_bad in ranked[start:end]) * (start + 1 + end) / 2
        start = end
    area = (ranks - bad * (bad + 1) / 2) / (bad * (len(ranked) - bad))
    return max(area, 1 - area)


def _spread(values: Sequence[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {f"p{p}": round(ordered[len(ordered) * p // 100], 2) for p in (5, 25, 50, 75, 95)}


def measure(book: Sequence[Application]) -> dict[str, object]:
    loans, failed = [item.loan for item in book], [item.defaulted for item in book]

    def share(test: Callable[[Loan], bool]) -> float:
        return round(sum(map(test, loans)) / len(loans), 3)

    def without(*hidden: str) -> float:
        kept = [
            chance({name: part for name, part in item.parts.items() if name not in hidden})
            for item in book
        ]
        return round(auc(kept, failed), 3)

    def alone(measures: Mapping[str, Measure]) -> dict[str, float]:
        scores = {name: auc([f(loan) for loan in loans], failed) for name, f in measures.items()}
        return {name: round(score, 3) for name, score in scores.items()}

    return {
        "rates": {
            "defaulted": round(sum(failed) / len(failed), 3),
            "no tax ID": share(lambda loan: loan.facts.tax_id is None),
            "request above the invoice": share(above_invoice),
            "sanctioned supplier": share(sanctioned_supplier),
            "sanctioned supplier country": share(sanctioned_country),
            "USD loan on a TZS account": share(usd_on_tzs),
            "operating loss": share(lambda loan: loan.facts.operating_income.amount < 0),
            "debt cover below 1": share(lambda loan: debt_cover(loan) < 1),
            "current ratio below 1": share(lambda loan: current_ratio(loan) < 1),
            "account overdrawn at a month end": share(lambda loan: low_balance(loan) < 0),
            "trading under two years": share(lambda loan: years_trading(loan) < 2),
        },
        "auc": {
            "the true chance of default": without(),
            "the true chance, without the shock": without("shock"),
            "the most CreditFacts can show": without("shock", "low_balance"),
            "each ratio alone": alone(RATIOS),
            "each fact alone": alone(FACTS),
        },
        "spread": {
            name: _spread([f(loan) for loan in loans])
            for name, f in RATIOS.items()
            if name in ("debt cover", "current ratio", "loan in months of inflow")
        },
    }
