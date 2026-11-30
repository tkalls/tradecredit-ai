"""find_quote and check_field: Colette's three rules on synthetic pages.

Red until Tobi types the two functions (brief 06). Remove pytestmark in that same commit.
"""

import pytest

from app.domain.documents import ParsedDocument
from app.domain.evidence import FieldCheck, Verdict, check_field, find_quote
from app.domain.extraction import Evidence

pytestmark = pytest.mark.xfail(
    raises=NotImplementedError, strict=True, reason="Tobi types find_quote and check_field"
)

REGISTRATION = "registration.pdf"
PAGES = (
    "Certificate of incorporation (synthetic)\nRegistration number: SYN-REG-5521\n"
    "Date of incorporation: 20/03/2019",
    "Tax ID: SYN-TIN-1234\nRegistered office: ZYVQ  TRADING CO\nPlot 12, Qevz Road",
)
DOCUMENTS = {REGISTRATION: ParsedDocument(REGISTRATION, PAGES, parser="test")}


def on(page: int, quote: str, document: str = REGISTRATION) -> Evidence:
    return Evidence(document=document, page=page, quote=quote)


def test_a_quote_across_a_line_break_is_found() -> None:
    text = "Invoice total\nUSD 12,500,000.00\nDue in 90 days"

    span = find_quote(text, "total USD 12,500,000.00")

    assert span is not None, "a line break in the page counts as a space in the quote"
    assert text[span[0] : span[1]] == "total\nUSD 12,500,000.00", "the span covers the page text"


def test_a_missing_quote_is_none() -> None:
    assert find_quote("Invoice total USD 12,500,000.00", "USD 9,999.00") is None, "not there"


@pytest.mark.parametrize("quote", ["", "   ", " \n\t "])
def test_an_empty_quote_is_none(quote: str) -> None:
    assert find_quote("Invoice total USD 12,500,000.00", quote) is None, "nothing to point at"


def test_offsets_count_characters_not_bytes() -> None:
    text = "✓ Tax ID: SYN-TIN-1234"  # ✓ is one character but three UTF-8 bytes

    span = find_quote(text, "SYN-TIN-1234")

    assert span == (10, 22), "Python string offsets, so text[start:end] is the quote"


def test_a_value_not_in_its_quote_fails() -> None:
    quote = "Date of incorporation: 20/03/2019"

    check = check_field("registration_date", "20/03/2020", on(1, quote), DOCUMENTS)

    assert check.verdict is Verdict.VALUE_NOT_IN_QUOTE, "a year off by one is caught (Qwen run)"


@pytest.mark.parametrize("printed", ["USD 12,500,000.00", "USD 12500000.00"])
def test_money_matches_with_or_without_thousands_separators(printed: str) -> None:
    page = f"Proforma invoice (synthetic)\nInvoice total {printed}"
    documents = {"invoice.pdf": ParsedDocument("invoice.pdf", (page,), parser="test")}
    evidence = on(1, f"Invoice total {printed}", document="invoice.pdf")

    check = check_field("invoice_total", "12500000.00", evidence, documents)

    assert check.verdict is Verdict.OK, "separators are formatting, not a different amount"
    assert check.span == find_quote(page, evidence.quote), "the span is where the quote sits"


def test_text_matches_ignoring_case_and_spacing() -> None:
    check = check_field("supplier_name", "Zyvq Trading Co", on(2, "ZYVQ TRADING CO"), DOCUMENTS)

    assert check.verdict is Verdict.OK, "case and runs of spaces are folded for text"


@pytest.mark.parametrize("dots", ["...", "…"])
def test_a_stitched_quote_fails(dots: str) -> None:
    page = f"Invoice total {dots} USD 12,500,000.00"
    documents = {"invoice.pdf": ParsedDocument("invoice.pdf", (page,), parser="test")}

    check = check_field("invoice_total", "12500000.00", on(1, page, "invoice.pdf"), documents)

    assert check.verdict is Verdict.STITCHED, "an ellipsis means the quote joins two places"


@pytest.mark.parametrize(
    "evidence",
    [
        on(2, "Registration number: SYN-REG-5521"),  # it is on page 1
        on(3, "Registration number: SYN-REG-5521"),  # the document has two pages
        on(1, "Registration number: SYN-REG-5521", document="bank_statement.pdf"),
    ],
    ids=["other-page", "no-such-page", "no-such-document"],
)
def test_a_quote_on_the_wrong_page_fails(evidence: Evidence) -> None:
    check = check_field("registration_number", "SYN-REG-5521", evidence, DOCUMENTS)

    assert check.verdict is Verdict.QUOTE_NOT_FOUND, "the quote must be on the page it names"


def test_no_value_and_no_evidence_is_absent() -> None:
    check = check_field("tax_id", None, None, DOCUMENTS)

    assert check == FieldCheck("tax_id", Verdict.ABSENT), "absent passes; the scorecard decides"
