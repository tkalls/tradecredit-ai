"""The month rows a bank statement prints, and the answer lined up against them."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from app.domain.documents import ParsedDocument
from app.domain.evidence import CURRENCY, MINUS, Verdict, find_quotes, printed_places
from app.domain.extraction import ExtractedApplication, MoneyField

_NAME = (
    r"(?:jan(?:uar[yi])?|feb(?:ruar[yi])?|mar(?:ch)?|machi|apr(?:ili?)?|may|mei|june?|juni|july?"
    r"|julai|aug(?:ust)?|agosti|sept?(?:ember|emba)?|oct(?:ober)?|okt(?:oba)?|nov(?:ember|emba)?"
    r"|dec(?:ember)?|des(?:emba)?)\b\.?"
)
_YEAR = r"[ \t]*[-/'’]?[ \t]*(?:20)?\d\d(?!\d)"
_DIGITS = r"(?:0?[1-9]|1[0-2])/20\d\d|20\d\d[-/](?:0[1-9]|1[0-2])"
# A month on its own needs an amount right after it: "May 5,000.00", never the "May" of "May 2026".
_ALONE = rf"{_NAME}(?=\s+(?:{CURRENCY}\s*)?[\d,]*(?:,\d{{3}}|\.\d\d))"
_CELL = rf"(?:(?:{CURRENCY}[ \t]*)?(?:{MINUS}|\()*\d[\d,]*(?:\.\d+)?[)-]?|{MINUS})(?!\S)"
_ROW = re.compile(
    rf"^[ \t]*(?P<month>{_NAME}{_YEAR}|{_DIGITS}|{_ALONE})(?P<cells>(?:\s+{_CELL})+)",
    re.IGNORECASE | re.MULTILINE,
)
_CELLS = re.compile(_CELL, re.IGNORECASE)
_INFLOW = re.compile(
    r"\b(?:credits?|deposits?|inflows?|receipts|money in|paid in|zilizoingia)\b", re.I
)
_COLUMN = re.compile(
    rf"{_INFLOW.pattern}|\b(?:debits?|withdrawals?|outflows?|payments|money out|paid out"
    r"|(?:opening |closing )?balance|net)\b",
    re.IGNORECASE,
)
_MONTH_HEADING = re.compile(r"month|mwezi|period|date|tarehe", re.IGNORECASE)
_NOT_READ = MoneyField(amount=None, currency=None, confidence=0, evidence=None)


@dataclass(frozen=True, slots=True)
class MonthRow:
    position: int  # the month's place in the statement; a month printed twice keeps its first
    document: str
    page: int
    start: int
    end: int
    inflow: tuple[int, int] | None  # its cell in the inflow column, if the headings name one


def month_rows(documents: Sequence[ParsedDocument]) -> tuple[MonthRow, ...]:
    """Every row of monthly totals the pack prints, in the order printed.

    Rows under an inflow heading win. Without one, two months in a row still make a table.
    shortcut: reads monthly totals only; add up the days when a statement lists transactions.
    """
    found = [row for document in documents for row in _rows_of(document)]
    under_heading = [row for row in found if row[1].inflow]
    positions: dict[str, int] = {}
    rows = []
    for month, row in under_heading or found:
        rows.append(replace(row, position=positions.setdefault(month, len(positions))))
    return tuple(rows) if under_heading or len(positions) > 1 else ()


def _rows_of(document: ParsedDocument) -> list[tuple[str, MonthRow]]:
    rows = []
    column = None  # carried over a page break, where the headings aren't printed again
    for page, text in enumerate(document.pages, start=1):
        above = 0
        for match in _ROW.finditer(text):
            cells = [cell.span() for cell in _CELLS.finditer(text, *match.span("cells"))]
            headings = [line.strip() for line in text[above : match.start()].splitlines()]
            column = _inflow_column([line for line in headings if line], len(cells), column)
            inflow = cells[column] if column is not None and column < len(cells) else None
            month = " ".join(match["month"].casefold().split())
            rows.append((month, MonthRow(0, document.name, page, *match.span(), inflow)))
            above = match.end()
    return rows


def _inflow_column(headings: Sequence[str], cells: int, before: int | None) -> int | None:
    """Which of a row's cells is the inflow: read from the lines above it, else as before.

    The headings are on one line, or one to a line when the PDF gives each cell its own.
    """
    if not headings:
        return before
    names = [match[0] for match in _COLUMN.finditer(headings[-1])]
    if len(names) != cells:
        names = list(headings[-cells:])
        if len(headings) <= cells or not _MONTH_HEADING.search(headings[-cells - 1]):
            return before
    return next((i for i, name in enumerate(names) if _INFLOW.search(name)), None)


def with_every_month(
    result: ExtractedApplication, documents: Sequence[ParsedDocument]
) -> ExtractedApplication:
    """The answer with each month at its place in the statement, and a blank where one is missing.

    A model that skips November gives December first. Left there, the November an officer types
    into monthly_inflows[0] would replace December. An answer whose months are out of order, or
    can't be found on the page, keeps its order and is flagged instead.
    """
    rows = month_rows(documents)
    if not rows:
        return result
    by_name = {document.name: document for document in documents}
    count = 1 + max(row.position for row in rows)
    months = [_quoted_as_printed(month, rows, by_name) for month in result.monthly_inflows]
    given = [month for month in months if month.amount is not None]
    read_from = [_row_of(month, rows, by_name) for month in given]
    found = [source[0].position if source else -1 for source in read_from]
    if -1 not in found and found == sorted(set(found)):
        placed = dict(zip(found, given, strict=True))
        months = [placed.get(position, _NOT_READ) for position in range(count)]
    months += [_NOT_READ] * (count - len(months))
    return result.model_copy(update={"monthly_inflows": months})


def _quoted_as_printed(
    month: MoneyField, rows: Sequence[MonthRow], documents: Mapping[str, ParsedDocument]
) -> MoneyField:
    """The month with its row's own words as the quote, if the model only added headings to them.

    "Month: Nov 2025, Credits: 21,400.00" is on no page: the headings are printed once, at the top.
    Without them it has to be exactly one row, up to its inflow or past it, or just that row's
    month and inflow. Anything else keeps its quote.
    """
    evidence = month.evidence
    document = documents.get(evidence.document) if evidence else None
    if evidence is None or document is None:
        return month
    if any(find_quotes(text, evidence.quote) for text in document.pages):
        return month
    claimed = [word for part in evidence.quote.split() if (word := part.strip(",:;|"))]
    headings = [_heading_words(text) for text in document.pages]
    printed = []
    for row in rows:
        text = document.pages[row.page - 1] if row.document == document.name else ""
        if not row.inflow or not text or text[slice(*row.inflow)] not in evidence.quote:
            continue
        whole = text[row.start : row.end].split()
        up_to = text[row.start : row.inflow[1]].split()
        name = match["month"].split() if (match := _ROW.match(text, row.start)) else []
        added = headings[row.page - 1] - {word.casefold() for word in whole}
        said = [word for word in claimed if word.casefold() not in added]
        if said == name + text[slice(*row.inflow)].split() or (
            len(said) >= len(up_to) and said == whole[: len(said)]
        ):
            printed.append((row.page, " ".join(up_to)))
    if len(printed) != 1:
        return month
    page, quote = printed[0]
    return month.model_copy(
        update={"evidence": evidence.model_copy(update={"page": page, "quote": quote})}
    )


def _heading_words(text: str) -> set[str]:
    """The words on lines without a digit: what a page prints around its figures."""
    lines = (line for line in text.splitlines() if not any(char.isdigit() for char in line))
    return {word.strip(",:;|").casefold() for line in lines for word in line.split()}


def row_at(rows: Sequence[MonthRow], document: str, page: int, at: int) -> MonthRow | None:
    """The month row printed at this spot, if there is one."""
    for row in rows:
        if (row.document, row.page) == (document, page) and row.start <= at < row.end:
            return row
    return None


def _row_of(
    month: MoneyField, rows: Sequence[MonthRow], documents: Mapping[str, ParsedDocument]
) -> tuple[MonthRow, bool] | None:
    """The row this month was read from, and whether from its inflow cell."""
    document = documents.get(month.evidence.document) if month.evidence else None
    if document is None:
        return None
    sources = [
        (row, row.inflow is None or row.inflow[0] <= start < row.inflow[1])
        for page, start, _ in printed_places(month, document)
        if (row := row_at(rows, document.name, page, start))
    ]
    return max(sources, key=lambda source: source[1], default=None)


def check_month(
    position: int,
    month: MoneyField,
    rows: Sequence[MonthRow],
    documents: Mapping[str, ParsedDocument],
) -> Verdict:
    """OK, or why this isn't the inflow of the statement's month at this position."""
    if month.amount is None:
        printed = any(row.position == position for row in rows)
        return Verdict.MISSING_MONTH if printed else Verdict.ABSENT
    source = _row_of(month, rows, documents)
    in_place = source is not None and source[0].position == position and source[1]
    return Verdict.OK if in_place else Verdict.WRONG_LABEL
