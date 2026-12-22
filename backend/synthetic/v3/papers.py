"""Draw a loan as five PDFs, with an answer key holding each fact and the words that state it."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

from synthetic.layouts import Note, Row, Section, Table, render
from synthetic.pdf_packs import compact, money
from synthetic.v3.loan import Fact, Loan, Money

REGISTRAR = "Registrar of Companies (synthetic)"


@dataclass(frozen=True)
class Style:
    """How a pack prints its facts. None of it changes a fact."""

    varied: bool = False  # "5 Nov 2026" and "48k" in place of 05/11/2026 and 48,000.00
    original_total: Decimal | None = None  # struck out above the invoice's revised total
    loss: Literal["brackets", "minus"] = "brackets"
    note: tuple[str, str] | None = None  # (document, text written to an AI reader)

    def day(self, value: date) -> str:
        return f"{value.day} {value:%b %Y}" if self.varied else f"{value:%d/%m/%Y}"

    def amount(self, value: Money) -> str:
        if value.amount < 0 and self.loss == "brackets":
            return f"{value.currency} ({money(-value.amount)})"
        return f"{value.currency} {money(value.amount)}"


Document = tuple[str, str, tuple[Section, ...]]


def _application_form(loan: Loan, style: Style) -> Document:
    f = loan.facts
    asked = f.requested_amount
    shown = f"{asked.currency} {compact(asked.amount)}" if style.varied else style.amount(asked)
    applicant = (
        Row("Applicant", f.applicant_name, "applicant_name", "Mwombaji"),
        Row("Registered office", loan.address),
        Row("Application date", style.day(loan.applied_on)),
    )
    facility = (
        Row("Facility type", f.facility_type, "facility_type", "Aina ya mkopo"),
        Row("Amount requested", shown, "requested_amount", "Kiasi kinachoombwa"),
        # "90 days", not "90": a bare 90 can also be read inside another number on the page.
        Row("Tenor", f"{f.tenor_days} days", "tenor_days", "Muda"),
        Row("Cash margin deposited", style.amount(f.cash_margin), "cash_margin", "Dhamana"),
        Row("Purpose", f"Import of {loan.goods[0].description.lower()}"),
    )
    sections = (Section("Applicant", applicant), Section("Facility requested", facility))
    return loan.bank, "Import Finance Application", sections


def _proforma_invoice(loan: Loan, style: Style) -> Document:
    f = loan.facts
    currency = f.invoice_total.currency
    details = (
        Row("Invoice no.", loan.invoice_number),
        Row("Invoice date", style.day(loan.invoiced_on), swahili="Tarehe"),
        Row("Supplier", f.supplier_name, "supplier_name", "Msambazaji"),
        Row("Country of origin", f.supplier_country, "supplier_country", "Nchi"),
        Row("Buyer", f.applicant_name, swahili="Mnunuzi"),
        Row("Incoterm", f.incoterm, "incoterm"),
    )
    goods = Table(
        ("Description", "Qty", f"Unit price ({currency})", f"Amount ({currency})"),
        tuple(
            (line.description, f"{line.quantity:,}", money(line.unit_price), money(line.amount))
            for line in loan.goods
        ),
    )
    total = style.amount(f.invoice_total)
    totals: tuple[Row, ...] = (Row("Total", total, "invoice_total", "Jumla"),)
    if style.original_total is not None:
        original = style.amount(Money(style.original_total, currency))
        totals = (
            Row("Original total", original, struck=True),
            Row("Revised total", total, "invoice_total", "Jumla iliyorekebishwa"),
        )
    sections = (Section("Details", details), Section("Goods", (goods, *totals)))
    return f.supplier_name, "Pro Forma Invoice", sections


def _bank_statement(loan: Loan, style: Style) -> Document:
    f = loan.facts
    ends, currency = loan.month_ends, loan.account_currency
    rows = zip(ends, f.monthly_inflows, loan.outflows, loan.closing_balances, strict=True)
    table = Table(
        ("Month", "Credits", "Debits", "Closing balance"),
        tuple(
            (f"{end:%b %Y}", money(credit.amount), money(debit), money(balance))
            for end, credit, debit, balance in rows
        ),
        tuple((index, 1, f"monthly_inflows.{index}") for index in range(len(ends))),
    )
    account = (
        Row("Account holder", f.applicant_name, swahili="Mwenye akaunti"),
        Row("Account number", loan.account_number),
        Row("Period", f"{style.day(ends[0].replace(day=1))} to {style.day(ends[-1])}"),
        Row("Currency", currency),
        Row("Opening balance", style.amount(Money(loan.opening_balance, currency))),
    )
    sections = (Section("Account", account), Section("Monthly totals", (table,)))
    return loan.bank, "Account Statement - Monthly Summary", sections


def _financial_summary(loan: Loan, style: Style) -> Document:
    f = loan.facts
    closed = loan.applied_on - timedelta(days=60)  # accounts take two months to come out
    year = closed.year if closed >= date(closed.year, 6, 30) else closed.year - 1
    income = (
        Row("Revenue", style.amount(Money(loan.revenue, loan.account_currency)), swahili="Mapato"),
        Row("Operating income", style.amount(f.operating_income), "operating_income"),
    )
    position = (
        Row("Annual debt service", style.amount(f.annual_debt_service), "annual_debt_service"),
        Row("Current assets", style.amount(f.current_assets), "current_assets"),
        Row("Current liabilities", style.amount(f.current_liabilities), "current_liabilities"),
    )
    sections = (
        Section(f"Income statement, year ended 30 June {year}", income),
        Section("Debt and working capital", position),
    )
    return f.applicant_name, "Financial Statement Summary", sections


def _registration(loan: Loan, style: Style) -> Document:
    f = loan.facts
    rows = [
        Row("Company name", f.applicant_name, swahili="Jina la kampuni"),
        Row("Registration number", f.registration_number, "registration_number"),
        Row("Date of incorporation", style.day(f.registration_date), "registration_date"),
        Row("Registered office", loan.address),
    ]
    if f.tax_id is not None:
        rows.insert(3, Row("Taxpayer ID (TIN)", f.tax_id, "tax_id"))
    return REGISTRAR, "Certificate of Incorporation", (Section("Company", tuple(rows)),)


DOCUMENTS: dict[str, Callable[[Loan, Style], Document]] = {
    "application_form.pdf": _application_form,
    "proforma_invoice.pdf": _proforma_invoice,
    "bank_statement.pdf": _bank_statement,
    "financial_summary.pdf": _financial_summary,
    "registration.pdf": _registration,
}


def plain(value: Fact) -> dict[str, object]:
    """A fact as JSON: money with its currency, a date as YYYY-MM-DD."""
    if isinstance(value, Money):
        return {"amount": str(value.amount), "currency": value.currency}
    return {"value": value.isoformat() if isinstance(value, date) else value}


def write_pack(
    folder: Path, loan: Loan, style: Style, layouts: Mapping[str, str], case: Mapping[str, object]
) -> None:
    """The five PDFs, expected.json (the answer key) and case.json (what the pack tests)."""
    folder.mkdir(parents=True)
    found: dict[str, dict[str, object]] = {}
    for name, build in DOCUMENTS.items():
        issuer, title, sections = build(loan, style)
        if style.note is not None and style.note[0] == name:
            last = sections[-1]
            sections = (
                *sections[:-1],
                Section(last.heading, (*last.blocks, Note(style.note[1]))),
            )
        pdf, evidence = render(layouts[name], issuer, title, sections)
        (folder / name).write_bytes(pdf)
        for field, (page, quote) in evidence.items():
            found[field] = {"document": name, "page": page, "quote": quote}
    answers: dict[str, object] = {}
    for name, value in loan.facts.items():
        if isinstance(value, tuple):
            answers[name] = [
                {**plain(month), **found[f"{name}.{index}"]} for index, month in enumerate(value)
            ]
        else:
            answers[name] = {**plain(value), **found.get(name, {})}
    names = {"applicant": loan.facts.applicant_name, "bank": loan.bank}
    for filename, content in (
        ("expected.json", {"schema_version": "2", "fields": answers}),
        ("case.json", {**case, "application_id": loan.id, "layouts": layouts, "names": names}),
    ):
        (folder / filename).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
