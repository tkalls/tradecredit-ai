"""Colette checks Remy's plate: is each extracted value really on the page it points at?

A field that fails goes to a reviewer before scoring. We never score a number we can't point to.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from app.domain.documents import ParsedDocument
from app.domain.extraction import Evidence


class Verdict(StrEnum):
    OK = "OK"
    ABSENT = "ABSENT"
    QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"
    VALUE_NOT_IN_QUOTE = "VALUE_NOT_IN_QUOTE"
    STITCHED = "STITCHED"


@dataclass(frozen=True, slots=True)
class FieldCheck:
    field: str
    verdict: Verdict
    span: tuple[int, int] | None = None  # where on the page, for the reviewer's highlight


_NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)([km]?)(?![a-z])", re.IGNORECASE)
_SCALE = {"": Decimal(1), "k": Decimal(1_000), "m": Decimal(1_000_000)}


def find_quote(text: str, quote: str) -> tuple[int, int] | None:
    """Where quote sits in text, ignoring runs of whitespace. None if it isn't there."""
    words = quote.split()
    if not words:
        return None
    pattern = r"\s+".join(re.escape(word) for word in words)
    match = re.search(pattern, text)
    return None if match is None else match.span()


def check_field(
    name: str,
    value_text: str | None,
    evidence: Evidence | None,
    documents: Mapping[str, ParsedDocument],
) -> FieldCheck:
    """Colette's three rules, in order. The first that fails is the reason."""
    if value_text is None and evidence is None:
        return FieldCheck(name, Verdict.ABSENT)
    if value_text is None or evidence is None:
        return FieldCheck(name, Verdict.QUOTE_NOT_FOUND)
    document = documents.get(evidence.document)
    if document is None or not 1 <= evidence.page <= len(document.pages):
        return FieldCheck(name, Verdict.QUOTE_NOT_FOUND)
    span = find_quote(document.pages[evidence.page - 1], evidence.quote)
    if span is None:
        return FieldCheck(name, Verdict.QUOTE_NOT_FOUND)
    if not _value_in_quote(value_text, evidence.quote):
        return FieldCheck(name, Verdict.VALUE_NOT_IN_QUOTE)
    if "..." in evidence.quote or "…" in evidence.quote:
        return FieldCheck(name, Verdict.STITCHED)
    return FieldCheck(name, Verdict.OK, span)


def _value_in_quote(value: str, quote: str) -> bool:
    """A number matches a whole number in the quote; text matches whole words, case folded."""
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return any(amount == Decimal(value) for amount in _printed_numbers(quote))
    return any(_has_words(spelling, quote) for spelling in _date_spellings(value))


def _printed_numbers(quote: str) -> list[Decimal]:
    """Every number in the quote as printed, commas dropped, "38.3k" and "49m" scaled out."""
    return [
        Decimal(digits.replace(",", "")) * _SCALE[suffix.lower()]
        for digits, suffix in _NUMBER.findall(quote)
    ]


def _date_spellings(value: str) -> list[str]:
    """A dd/mm/yyyy value plus the other ways documents print that date; anything else as is."""
    try:
        day = datetime.strptime(value, "%d/%m/%Y").date()
    except ValueError:
        return [value]
    return [value, f"{day.day} {day:%b %Y}", f"{day:%d %b %Y}", f"{day.day} {day:%B %Y}", str(day)]


def _has_words(value: str, quote: str) -> bool:
    words = r"\s+".join(re.escape(word) for word in value.casefold().split())
    return re.search(rf"(?<![\w-]){words}(?![\w-])", quote.casefold()) is not None
