"""crosscheck: the label, the currency and the blanks around a value that is really on the page."""

import time
from datetime import date
from decimal import Decimal

import pytest

from app.domain.crosscheck import crosscheck
from app.domain.documents import ParsedDocument
from app.domain.evidence import AnyField, FieldCheck, Verdict, check_field, value_text
from app.domain.extraction import DateField, Evidence, IntField, MoneyField, TextField


def on(quote: str | None, document: str = "doc.pdf", page: int = 1) -> Evidence | None:
    return Evidence(document=document, page=page, quote=quote) if quote else None


def money(amount: str | None, quote: str | None = None, currency: str = "USD") -> MoneyField:
    return MoneyField(
        amount=None if amount is None else Decimal(amount),
        currency=None if amount is None else currency,
        confidence=0.9,
        evidence=on(quote),
    )


def text(value: str | None, quote: str | None = None) -> TextField:
    return TextField(value=value, confidence=0.9, evidence=on(quote or value))


BLANK = text(None)


def verdict(name: str, field: AnyField, *pages: str) -> Verdict:
    """check_field, then crosscheck, for one field of a one-document pack."""
    documents = [ParsedDocument("doc.pdf", pages, "test")]
    by_name = {document.name: document for document in documents}
    checks = [check_field(name, value_text(field), field.evidence, by_name)]
    (check,) = crosscheck([(name, field)], checks, documents)
    return check.verdict


ONE_LINE = "Current assets: USD 9,000.00\nCurrent liabilities: USD 4,000.00"
LABEL_ABOVE = "Current assets\nUSD 9,000.00\nCurrent liabilities\nUSD 4,000.00"
CAPITALS = "CURRENT ASSETS\n9,000.00\nCURRENT LIABILITIES\n4,000.00"
SIDE_BY_SIDE = "Current assets: 9,000.00 Current liabilities: 4,000.00"
NO_COLON = "Total current assets USD 9,000.00\nTotal current liabilities USD 4,000.00"
CURRENCY_APART = "Current assets\nUSD\n9,000.00\nCurrent liabilities\nUSD\n4,000.00"


@pytest.mark.parametrize(
    "page", [ONE_LINE, LABEL_ABOVE, CAPITALS, SIDE_BY_SIDE, NO_COLON, CURRENCY_APART]
)
def test_a_value_printed_under_another_fields_label_is_flagged(page: str) -> None:
    right = verdict("current_assets", money("9000.00", "9,000.00"), page)
    swapped = verdict("current_assets", money("4000.00", "4,000.00"), page)

    assert right is Verdict.OK, "9,000.00 is printed as current assets"
    assert swapped is Verdict.WRONG_LABEL, "4,000.00 is printed as current liabilities"


def test_a_label_inside_the_quote_counts_too() -> None:
    swapped = money("4000.00", "Current liabilities: USD 4,000.00")

    assert verdict("current_assets", swapped, ONE_LINE) is Verdict.WRONG_LABEL


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("invoice_total", "Original total"),
        ("invoice_total", "Subtotal"),
        ("operating_income", "Mapato / Revenue"),
        ("operating_income", "Non-operating income"),
        ("current_assets", "Non-current assets"),
        ("current_assets", "Net current assets"),
        ("requested_amount", "Jumla / Total"),
        ("cash_margin", "Kiasi kinachoombwa / Amount requested"),
    ],
)
def test_a_figure_with_a_different_meaning_is_flagged(name: str, label: str) -> None:
    for page in (f"{label}: USD 5,000.00", f"{label}\nUSD 5,000.00"):
        found = verdict(name, money("5000.00", "USD 5,000.00"), page)
        assert found is Verdict.WRONG_LABEL, f"{label!r} is not {name}"


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("invoice_total", "Jumla / Total"),
        ("invoice_total", "Jumla iliyorekebishwa / Revised total"),
        ("invoice_total", "TOTAL (USD)"),
        ("operating_income", "Operating profit/(loss)"),
        ("operating_income", "Operating (loss)/profit"),
        ("current_assets", "Current assets as at 30 June 2026"),
        ("requested_amount", "Total amount requested"),
        ("requested_amount", "Facility limit sought"),
        ("annual_debt_service", "Yearly instalments"),
    ],
)
def test_the_fields_own_wording_and_unknown_wording_pass(name: str, label: str) -> None:
    for page in (f"{label}: USD 5,000.00", f"{label}\nUSD 5,000.00"):
        found = verdict(name, money("5000.00", "USD 5,000.00"), page)
        assert found is Verdict.OK, f"{label!r} is no proof of a mistake for {name}"


def test_an_unknown_label_is_not_mistaken_for_the_line_above() -> None:
    page = "Current assets: USD 9,000.00\nYearly instalments: USD 4,000.00"

    found = verdict("annual_debt_service", money("4000.00", "USD 4,000.00"), page)

    assert found is Verdict.OK, "'Current assets' already has its own value"


def test_a_second_column_is_left_alone() -> None:
    page = "Current assets 9,000.00 8,000.00"

    found = verdict("current_liabilities", money("8000.00", "8,000.00"), page)

    assert found is Verdict.OK, "last year's column has no label of its own next to it"


def test_swapped_ids_and_names_are_flagged() -> None:
    page = (
        "Registration number\nSYN-REG-5521\nTaxpayer ID (TIN)\nSYN-TIN-1234\n"
        "Supplier: Zyvq Export Co\nBuyer: Qevz Imports Ltd"
    )
    borrowed = {
        "tax_id": "SYN-REG-5521",
        "registration_number": "SYN-TIN-1234",
        "applicant_name": "Zyvq Export Co",
        "supplier_name": "Qevz Imports Ltd",
    }

    found = {name: verdict(name, text(value), page) for name, value in borrowed.items()}

    assert set(found.values()) == {Verdict.WRONG_LABEL}, found
    assert verdict("tax_id", text("SYN-TIN-1234"), page) is Verdict.OK
    assert verdict("applicant_name", text("Qevz Imports Ltd"), page) is Verdict.OK, "the buyer"


def test_a_name_in_the_letterhead_takes_the_label_it_has_lower_down() -> None:
    page = "Zyvq Export Co\nPro forma invoice\nSupplier: Zyvq Export Co\nBuyer: Qevz Imports Ltd"

    assert verdict("supplier_name", text("Zyvq Export Co"), page) is Verdict.OK
    assert verdict("applicant_name", text("Zyvq Export Co"), page) is Verdict.WRONG_LABEL


def test_a_date_under_another_label_is_flagged() -> None:
    page = "Invoice date: 09/11/2026\nDate of incorporation: 12 May 2016"
    invoice = DateField(value=date(2026, 11, 9), confidence=1, evidence=on("09/11/2026"))
    founded = DateField(value=date(2016, 5, 12), confidence=1, evidence=on("12 May 2016"))

    assert verdict("registration_date", invoice, page) is Verdict.WRONG_LABEL
    assert verdict("registration_date", founded, page) is Verdict.OK


@pytest.mark.parametrize(
    "page",
    [
        "Total: USD 5,000.00",
        "Total\nUSD\n5,000.00",
        "Total: 5,000.00 USD",
        "Total: US$5,000.00",
        "Total: USD (5,000.00)",
        "Total (USD): 5,000.00",
        "Total (USD)\n5,000.00",
        "Currency: USD\nTotal: 5,000.00",
        "Sarafu / Currency\nUSD\nTotal\n5,000.00",
        "All amounts in USD\nTotal: 5,000.00",
        "Description\nAmount (USD)\nPumps\n5,000.00\nTotal\n5,000.00",
    ],
)
def test_another_currency_than_the_printed_one_is_flagged(page: str) -> None:
    sign = "-" if "(5" in page else ""
    quote = "Total\n5,000.00" if page.count("5,000.00") > 1 else "5,000.00"

    dollars = verdict("invoice_total", money(f"{sign}5000.00", quote, "USD"), page)
    shillings = verdict("invoice_total", money(f"{sign}5000.00", quote, "TZS"), page)

    assert dollars is Verdict.OK, "as printed"
    assert shillings is Verdict.WRONG_CURRENCY, "dollars read as shillings"


def test_the_currency_beside_the_number_beats_the_documents_own() -> None:
    page = "Currency: TZS\nTotal: USD 5,000.00"

    assert verdict("invoice_total", money("5000.00", "5,000.00", "USD"), page) is Verdict.OK
    wrong = verdict("invoice_total", money("5000.00", "5,000.00", "TZS"), page)
    assert wrong is Verdict.WRONG_CURRENCY


def test_an_unprinted_currency_and_a_delivery_term_are_no_proof() -> None:
    for page in ("Total: 5,000.00", "Total CIF 5,000.00"):
        found = verdict("invoice_total", money("5000.00", "5,000.00", "TZS"), page)
        assert found is Verdict.OK, "nothing on the page names a different currency"


@pytest.mark.parametrize(
    ("name", "page"),
    [
        ("tax_id", "Taxpayer ID (TIN): SYN-TIN-247-653-Q"),
        ("tax_id", "Taxpayer ID (TIN)\nSYN-TIN-247-653-Q\nRegistered office\nPlot 9"),
        ("tax_id", "TIN: 123-456-789"),
        ("supplier_name", "Msambazaji / Supplier\nZyvq Export Co"),
        ("supplier_country", "Country of origin: Xorqel-2"),
        ("invoice_total", "Jumla / Total\nTZS\n67,800,000.00"),
        ("operating_income", "Operating income: USD (12,000.00)"),
        ("current_assets", "CURRENT ASSETS\nUSD 9,000.00"),
        ("registration_date", "Date of incorporation\n19 Oct 2013"),
        ("tenor_days", "Muda (siku) / Tenor (days)\n180"),
        ("incoterm", "Incoterm: CFR"),
    ],
)
def test_a_blank_the_page_does_state_is_missed(name: str, page: str) -> None:
    kinds: dict[str, AnyField] = {
        "registration_date": DateField(value=None, confidence=0, evidence=None),
        "tenor_days": IntField(value=None, confidence=0, evidence=None),
        **dict.fromkeys(("invoice_total", "operating_income", "current_assets"), money(None)),
    }

    found = verdict(name, kinds.get(name, BLANK), "Cover page", page)

    assert found is Verdict.MISSED, f"the page prints a {name}"


@pytest.mark.parametrize(
    ("name", "page"),
    [
        ("tax_id", "Company name: Qevz Imports Ltd\nRegistration number: SYN-REG-5521"),
        ("tax_id", "Taxpayer ID (TIN):\nRegistered office: Plot 2551, Qwyl Road"),
        ("tax_id", "Taxpayer ID (TIN)\nRegistered office\nPlot 2551, Qwyl Road"),
        ("tax_id", "Taxpayer ID (TIN): not provided"),
        ("tax_id", "Taxpayer ID (TIN)\n\nTEST DOCUMENT | Page 1 of 1"),
        ("tax_id", "Quote your tax ID in all letters about form 20261"),
        ("supplier_name", "Supplier:\nCountry of origin: Xorqel-2"),
        ("supplier_name", "Supplier\nNchi / Country of origin\nXorqel-2"),
        ("supplier_name", "Supplier: N/A"),
        ("incoterm", "Incoterm\nGoods"),
    ],
)
def test_a_label_with_nothing_after_it_stays_absent(name: str, page: str) -> None:
    assert verdict(name, BLANK, page) is Verdict.ABSENT, "the document leaves it blank"


@pytest.mark.parametrize(
    "page",
    ["Current assets:\nCurrent liabilities: 4,000.00", "Cash margin: 20%\nCurrent assets\nGoods"],
)
def test_a_money_label_without_an_amount_stays_absent(page: str) -> None:
    assert verdict("current_assets", money(None), page) is Verdict.ABSENT
    assert verdict("cash_margin", money(None), page) is Verdict.ABSENT, "a rate isn't an amount"


def test_a_failed_check_is_never_softened() -> None:
    documents = [ParsedDocument("doc.pdf", (ONE_LINE,), "test")]
    fields = [("current_assets", money("9000.00", "USD 9,000.00"))]

    for failed in set(Verdict) - {Verdict.OK, Verdict.ABSENT}:
        before = [FieldCheck("current_assets", failed)]
        assert crosscheck(fields, before, documents) == tuple(before), "it keeps its own reason"


@pytest.mark.parametrize(
    "page",
    ["Total / " * 25_000, "Tenor (" * 25_000, "TIN" + " " * 200_000, "Supplier" + "\n" * 200_000],
    ids=["slashes", "brackets", "spaces", "line breaks"],
)
def test_a_hostile_page_cannot_hold_up_the_worker(page: str) -> None:
    began = time.perf_counter()

    for name in ("invoice_total", "tenor_days", "tax_id", "supplier_name"):
        verdict(name, BLANK, page)

    assert time.perf_counter() - began < 5, "under a second on a laptop; minutes if it backtracks"
