"""The month rows of a bank statement: every one present, in its place, from the inflow column."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain.crosscheck import crosscheck
from app.domain.decision import Correction
from app.domain.documents import ParsedDocument
from app.domain.evidence import FieldCheck, Verdict
from app.domain.extraction import Evidence, ExtractedApplication, MoneyField
from app.domain.facts import facts_from
from app.domain.ports import ExtractionRecord
from app.domain.statement import month_rows
from app.services.extract import extract_application

MONTHS = ("Nov 2025", "Dec 2025", "Jan 2026", "Feb 2026")
CREDITS = ("5,100.00", "5,200.00", "5,300.00", "5,400.00")
DEBITS = ("4,100.00", "4,200.00", "4,300.00", "4,400.00")
BALANCE = ("1,000.00", "2,000.00", "3,000.00", "4,000.00")
ROWS = tuple(zip(MONTHS, CREDITS, DEBITS, BALANCE, strict=True))
HEAD = ("Month", "Credits", "Debits", "Closing balance")
A_CELL_A_LINE = "Currency: USD\n" + "\n".join("\n".join(row) for row in (HEAD, *ROWS)) + "\nEnd"
A_ROW_A_LINE = "Currency: USD\n" + "\n".join(" ".join(row) for row in (HEAD, *ROWS)) + "\nEnd"


def inflow(quote: str, page: int = 1, document: str = "statement.pdf") -> MoneyField:
    amount = Decimal(quote.split()[-1].replace(",", ""))
    evidence = Evidence(document=document, page=page, quote=quote)
    return MoneyField(amount=amount, currency="USD", confidence=1, evidence=evidence)


def said(quote: str, amount: str) -> MoneyField:
    """An inflow whose quote doesn't end with its amount."""
    return inflow(amount).model_copy(
        update={"evidence": Evidence(document="statement.pdf", page=1, quote=quote)}
    )


def read(months: list[MoneyField], *pages: str) -> ExtractionRecord:
    """The extract stage on a one-document pack where only the statement months were read."""
    blank: dict[str, Any] = {"confidence": 0, "evidence": None}
    answer: dict[str, Any] = {
        name: {**blank, "amount" if field.annotation is MoneyField else "value": None}
        for name, field in ExtractedApplication.model_fields.items()
    }
    answer["monthly_inflows"] = [month.model_dump() for month in months]
    llm = FakeLLM({"ExtractedApplication": ExtractedApplication.model_validate(answer)})
    return extract_application("a", [ParsedDocument("statement.pdf", pages, "test")], llm)


def verdicts(record: ExtractionRecord) -> list[Verdict]:
    return [check.verdict for check in record.checks if check.field.startswith("monthly_inflows")]


OK, MISSING, WRONG = Verdict.OK, Verdict.MISSING_MONTH, Verdict.WRONG_LABEL


@pytest.mark.parametrize("page", [A_CELL_A_LINE, A_ROW_A_LINE], ids=["cells", "rows"])
def test_every_month_in_its_place_passes(page: str) -> None:
    record = read([inflow(quote) for quote in CREDITS], page)

    assert verdicts(record) == [OK] * 4


@pytest.mark.parametrize("page", [A_CELL_A_LINE, A_ROW_A_LINE], ids=["cells", "rows"])
@pytest.mark.parametrize(
    "kept", [(), (0,), (1, 2, 3), (0, 1, 3)], ids=["none", "first", "all-but-first", "a-gap"]
)
def test_each_month_left_out_is_flagged_at_its_own_position(page: str, kept: tuple[int]) -> None:
    record = read([inflow(CREDITS[i]) for i in kept], page)

    assert verdicts(record) == [OK if i in kept else MISSING for i in range(4)], (
        "monthly_inflows[i] is the statement's month i, whichever months were read"
    )


def test_an_officer_can_type_a_missing_month_without_losing_another() -> None:
    record = read([inflow(quote) for quote in CREDITS[1:]], A_CELL_A_LINE)
    at = datetime(2026, 12, 22, tzinfo=UTC)
    typed = Correction("monthly_inflows[0]", "5100.00", "USD", "officer-1", "on page 1", at)

    facts = facts_from(record.result, [typed])

    amounts = [month.amount for month in facts.monthly_inflows if month]
    assert amounts == [Decimal(c.replace(",", "")) for c in CREDITS], "November joins the rest"


def test_a_complete_answer_is_stored_as_the_model_gave_it() -> None:
    months = [inflow(quote) for quote in CREDITS]

    assert read(months, A_CELL_A_LINE).result.monthly_inflows == months


@pytest.mark.parametrize("page", [A_CELL_A_LINE, A_ROW_A_LINE], ids=["cells", "rows"])
@pytest.mark.parametrize(
    "form",
    [
        "Month: {}, Credits: {}",
        "{} Credits {}",
        "{}: Credits: {}",
        "{} | {}",
        "Credits\nDebits\n{}\n{}\n{}\n{}",
        "Month: {}, Credits: {}, Debits: {}, Closing balance: {}",
    ],
)
def test_a_row_quoted_with_its_headings_is_stored_as_the_page_prints_it(
    page: str, form: str
) -> None:
    record = read([said(form.format(*row), row[1]) for row in ROWS], page)

    assert verdicts(record) == [OK] * 4
    quotes = [month.evidence and month.evidence.quote for month in record.result.monthly_inflows]
    assert quotes == [f"{month} {credit}" for month, credit, *_ in ROWS]


def test_a_row_with_the_inflow_further_along_is_quoted_up_to_it() -> None:
    page = "Month Debits Credits\nNov 2025 4,100.00 5,100.00\nDec 2025 4,200.00 5,200.00"
    record = read([inflow("Month: Nov 2025, Credits: 5,100.00"), inflow("5,200.00")], page)

    assert verdicts(record) == [OK, OK]
    evidence = record.result.monthly_inflows[0].evidence
    assert evidence and evidence.quote == "Nov 2025 4,100.00 5,100.00"


@pytest.mark.parametrize(
    ("quote", "amount"),
    [
        ("Month: Nov 2025, Credits: 5,900.00", "5,900.00"),
        ("Month: Nov 2025, Credits: 5,200.00", "5,200.00"),
        ("Month: Nov 2025, Debits: 4,100.00", "4,100.00"),
        ("Month: Nov 2025, Credits (corrected): 5,100.00", "5,100.00"),
        ("Month: Nov 2025, Credits: 5,100.00, Debits: 4,900.00", "5,100.00"),
    ],
    ids=["no such amount", "another month's", "another column", "added words", "a wrong cell"],
)
def test_headings_dont_excuse_a_quote_that_says_anything_else(quote: str, amount: str) -> None:
    record = read([said(quote, amount), *map(inflow, CREDITS[1:])], A_CELL_A_LINE)

    assert verdicts(record)[0] is Verdict.QUOTE_NOT_FOUND
    kept = record.result.monthly_inflows[0].evidence
    assert kept and kept.quote == quote, "a reviewer sees what the model said"


def test_a_whole_row_is_never_the_evidence_for_another_of_its_cells() -> None:
    quote = "Month: Nov 2025, Credits: 5,100.00, Debits: 4,100.00"

    record = read([said(quote, "4,100.00"), *map(inflow, CREDITS[1:])], A_CELL_A_LINE)

    assert verdicts(record)[0] is not OK, "the row is real, but the amount is the debits"


def test_months_out_of_order_are_flagged_where_they_stand() -> None:
    order = (1, 0, 2, 3)

    record = read([inflow(CREDITS[i]) for i in order], A_CELL_A_LINE)

    assert verdicts(record) == [WRONG, WRONG, OK, OK], "the first two swapped places"


@pytest.mark.parametrize("page", [A_CELL_A_LINE, A_ROW_A_LINE], ids=["cells", "rows"])
@pytest.mark.parametrize("column", [DEBITS, BALANCE], ids=["debits", "balance"])
def test_another_column_is_not_the_inflow(page: str, column: tuple[str, ...]) -> None:
    record = read([inflow(quote) for quote in column], page)

    assert verdicts(record) == [WRONG] * 4, "money going out isn't money coming in"


def test_a_whole_row_as_the_quote_passes_even_when_two_cells_are_equal() -> None:
    page = "Month Debits Credits\nNov 2025 5,100.00 5,100.00\nDec 2025 4,000.00 5,200.00"
    rows = [inflow("Nov 2025 5,100.00 5,100.00"), inflow("Dec 2025 4,000.00 5,200.00")]

    assert verdicts(read(rows, page)) == [OK, OK], "the inflow cell is one of them"


def test_a_figure_from_outside_the_table_is_not_a_month() -> None:
    page = A_CELL_A_LINE + "\nTotal credits\n21,000.00"

    record = read([inflow(quote) for quote in (*CREDITS, "21,000.00")], page)

    assert verdicts(record) == [OK] * 4 + [WRONG], "the statement prints four months, not five"


def test_a_second_table_without_an_inflow_column_is_not_the_statement() -> None:
    page = A_CELL_A_LINE + "\nLoan account\nMonth\nPayments\nNov 2025\n700.00\nDec 2025\n800.00"

    record = read([inflow("700.00"), inflow("800.00")], page)

    assert verdicts(record) == [WRONG, WRONG, MISSING, MISSING], "loan payments aren't inflows"


def test_a_months_total_is_no_other_fields_amount() -> None:
    page = A_CELL_A_LINE
    documents = [ParsedDocument("statement.pdf", (page,), "test")]
    field = inflow(CREDITS[0])

    (check,) = crosscheck([("requested_amount", field)], [FieldCheck("", OK)], documents)

    assert check.verdict is WRONG, "a line of the statement isn't the amount asked for"


def test_a_table_carried_on_to_the_next_page_keeps_its_columns() -> None:
    first = "\n".join("\n".join(row) for row in (HEAD, *ROWS[:2]))
    second = "Zyvq Bank\nPage 2\n" + "\n".join("\n".join(row) for row in ROWS[2:])
    right = [inflow(quote, page) for quote, page in zip(CREDITS, (1, 1, 2, 2), strict=True)]
    wrong = [*right[:3], inflow(DEBITS[3], 2)]

    assert verdicts(read(right, first, second)) == [OK] * 4
    assert verdicts(read(wrong, first, second)) == [OK] * 3 + [WRONG]


@pytest.mark.parametrize(
    "months",
    [
        ("November 2025", "December 2025", "January 2026", "February 2026"),
        ("Nov-25", "Dec-25", "Jan-26", "Feb-26"),
        ("11/2025", "12/2025", "01/2026", "02/2026"),
        ("2025-11", "2025-12", "2026-01", "2026-02"),
        ("Novemba 2025", "Desemba 2025", "Januari 2026", "Februari 2026"),
        ("November", "December", "January", "February"),
    ],
)
def test_the_ways_a_statement_prints_a_month(months: tuple[str, ...]) -> None:
    rows = [f"{month} {credit}" for month, credit in zip(months, CREDITS, strict=True)]
    page = "Mwezi / Month\nCredits\n" + "\n".join(rows)

    assert verdicts(read([inflow(CREDITS[0])], page)) == [OK, MISSING, MISSING, MISSING]


@pytest.mark.parametrize(
    "page",
    [
        "Statement for May 2026\nMay 2026\nPrepared by the branch",
        "Period: 1 May 2026 to 31 Oct 2026",
        "Date of incorporation\n26 May 2022\n5,000.00",
        "May 2026\n5,000.00",
        "02/05/2026 Cash deposit 5,000.00\n03/05/2026 Cash deposit 6,000.00",
    ],
    ids=["a-heading", "a-period", "a-date", "one-month-alone", "daily-lines"],
)
def test_a_month_that_heads_no_table_is_not_a_row(page: str) -> None:
    assert month_rows([ParsedDocument("doc.pdf", (page,), "test")]) == ()


def test_the_same_month_in_two_tables_is_one_month() -> None:
    page = A_CELL_A_LINE + "\nSummary\n" + A_CELL_A_LINE
    quotes = [f"{month}\n{credit}" for month, credit in zip(MONTHS, CREDITS, strict=True)]

    assert verdicts(read([inflow(quote) for quote in quotes], page)) == [OK] * 4
