"""Colette checks Remy's plate: is each extracted value really on the page it points at?

A field that fails goes to a reviewer before scoring. We never score a number we can't point to.
"""

from collections.abc import Mapping
from dataclasses import dataclass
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


def find_quote(text: str, quote: str) -> tuple[int, int] | None:
    """Where quote sits in text, ignoring runs of whitespace. None if it isn't there."""
    # Join the quote's words with r"\s+", escape each word, re.search, return match.span().
    # An empty or all-space quote is None. (The research note, section 4.4, has the shape.)
    raise NotImplementedError("Tobi types this (brief 06)")


def check_field(
    name: str,
    value_text: str | None,
    evidence: Evidence | None,
    documents: Mapping[str, ParsedDocument],
) -> FieldCheck:
    """Colette's three rules, in order. The first that fails is the reason."""
    # value is None and evidence is None   -> FieldCheck(name, Verdict.ABSENT)
    # 1. the document exists and has that page, and find_quote(page_text, quote) is not None
    #                                       -> else Verdict.QUOTE_NOT_FOUND
    # 2. the value, normalised, appears inside the quote, normalised, as a whole number or word
    #    (money: digits and the decimal point only, so "12,500,000.00" matches "12500000.00",
    #     but 2500000.00 must not match inside 12,500,000.00; compare the quote's numbers as
    #     Decimals; text: case and whitespace folded, SYN-REG-552 not inside SYN-REG-5521)
    #                                       -> else Verdict.VALUE_NOT_IN_QUOTE
    # 3. the quote has no "..." or "…" (stitched from two places) -> else Verdict.STITCHED
    # all pass                              -> Verdict.OK, with the span from find_quote
    raise NotImplementedError("Tobi types this (brief 06)")
