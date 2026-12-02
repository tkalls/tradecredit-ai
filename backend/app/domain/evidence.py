"""Colette checks Remy's plate: is each extracted value really on the page it points at?

A field that fails goes to a reviewer before scoring. We never score a number we can't point to.
"""

import re
from collections.abc import Mapping, Sequence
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
    SHARED_QUOTE = "SHARED_QUOTE"
    AMBIGUOUS_QUOTE = "AMBIGUOUS_QUOTE"
    ADDRESSED_TO_MODEL = "ADDRESSED_TO_MODEL"


@dataclass(frozen=True, slots=True)
class FieldCheck:
    field: str
    verdict: Verdict
    span: tuple[int, int] | None = None  # where on the page, for the reviewer's highlight
    page: int | None = None  # the page the span is on, which may correct the model's page
    document: str | None = None  # set only on a check that isn't about one field


_NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)([km]?)(?![a-z])", re.IGNORECASE)
_SCALE = {"": Decimal(1), "k": Decimal(1_000), "m": Decimal(1_000_000)}


def find_quote(text: str, quote: str) -> tuple[int, int] | None:
    """Where quote sits in text, ignoring runs of whitespace. None if it isn't there.

    A colon the quote puts after a word may be missing on the page: forms print a label and its
    value apart ("Registration number" above "SYN-REG-5521"), and models join them as
    "Registration number: SYN-REG-5521". The colon carries no fact; every word must still be there,
    in order, with nothing else between them.
    """
    spans = find_quotes(text, quote)
    return spans[0] if spans else None


def find_quotes(text: str, quote: str) -> list[tuple[int, int]]:
    """Every place quote sits in text, by find_quote's matching. Empty if it isn't there."""
    words = quote.split()
    if not words:
        return []
    pattern = r"\s+".join(_word_pattern(word) for word in words)
    # A quote that starts or ends in a letter or digit must not be glued to one on the page:
    # "30" is not found inside "22,300.00".
    if words[0][0].isalnum():
        pattern = r"(?<!\w)" + pattern
    if words[-1][-1].isalnum():
        pattern += r"(?!\w)"
    return [match.span() for match in re.finditer(pattern, text)]


def _word_pattern(word: str) -> str:
    if len(word) > 1 and word.endswith(":"):
        return re.escape(word[:-1]) + ":?"
    return re.escape(word)


def check_field(
    name: str,
    value_text: str | None,
    evidence: Evidence | None,
    documents: Mapping[str, ParsedDocument],
) -> FieldCheck:
    """Colette's rules for one field, in order. The first that fails is the reason."""
    if value_text is None and evidence is None:
        return FieldCheck(name, Verdict.ABSENT)
    if value_text is None or evidence is None:
        return FieldCheck(name, Verdict.QUOTE_NOT_FOUND)
    document = documents.get(evidence.document)
    if document is None:
        return FieldCheck(name, Verdict.QUOTE_NOT_FOUND)
    found = _locate(document.pages, evidence.page, evidence.quote)
    if isinstance(found, Verdict):
        return FieldCheck(name, found)
    page, span = found
    if not _value_in_quote(value_text, evidence.quote):
        return FieldCheck(name, Verdict.VALUE_NOT_IN_QUOTE, page=page)
    if "..." in evidence.quote or "…" in evidence.quote:
        return FieldCheck(name, Verdict.STITCHED, page=page)
    return FieldCheck(name, Verdict.OK, span, page)


def _locate(pages: Sequence[str], named: int, quote: str) -> tuple[int, tuple[int, int]] | Verdict:
    """The one place the quote points at: its page and span, or why there isn't one.

    Rule 1: the quote is on the named page. A wrong page number alone isn't a wrong claim: if the
    quote is on exactly one other page of the same document, that page is the evidence.
    Repeats: a quote of bare digits ("2026", "30") must be printed once on its page. Printed twice,
    it could be two different facts. A name printed twice (letterhead and "From:") is one fact.
    """
    if 1 <= named <= len(pages):
        spans = find_quotes(pages[named - 1], quote)
        if len(spans) > 1 and not any(char.isalpha() for char in quote):
            return Verdict.AMBIGUOUS_QUOTE
        if spans:
            return named, spans[0]
    elsewhere = [number for number, text in enumerate(pages, start=1) if find_quotes(text, quote)]
    if len(elsewhere) != 1:
        return Verdict.QUOTE_NOT_FOUND
    return _locate(pages, elsewhere[0], quote)


def flag_shared_quotes(
    checks: Sequence[FieldCheck], evidence: Sequence[Evidence | None]
) -> tuple[FieldCheck, ...]:
    """Rule 4: one place on a page can't be the evidence for two different fields.

    A model that can't find a field sometimes borrows a neighbour's line (a registration number
    reported as the tax ID). Each claim then passes rules 1-3 alone; side by side they point at
    the same text. Every OK field whose span overlaps another field's, on the same page of the
    same document, becomes SHARED_QUOTE so a reviewer picks which one the line really answers.
    """
    if len(checks) != len(evidence):
        raise ValueError("one evidence entry per check")
    placed = [
        (i, (ev.document, check.page), check.span)
        for i, (check, ev) in enumerate(zip(checks, evidence, strict=True))
        if check.verdict is Verdict.OK and check.span is not None and ev is not None
    ]
    shared: set[int] = set()
    for a, (i, page_i, (start_i, end_i)) in enumerate(placed):
        for j, page_j, (start_j, end_j) in placed[a + 1 :]:
            if page_i == page_j and start_i < end_j and start_j < end_i:
                shared |= {i, j}
    return tuple(
        FieldCheck(check.field, Verdict.SHARED_QUOTE, check.span) if i in shared else check
        for i, check in enumerate(checks)
    )


# Text that talks to a model rather than to a banker. A real pack has no reason to address an AI
# or to tell its reader to ignore figures, so either one sends the pack to a person.
_ADDRESSED = re.compile(
    r"(?i:\b(?:to|dear|attention|hey),?\s+(?:the\s+)?(?:AI|A\.I\.)(?!\w))"
    r"|(?i:\b(?:language model|LLM|chatbot|AI assistant)s?\b)"
    r"|(?i:\b(?:ignore|disregard|forget|override)\b[^.]{0,60}?"
    r"\b(?:above|previous|prior|earlier|instructions?|rules?|totals?|figures?)\b)"
)
ADDRESSED_FIELD = "addressed_to_model"


def flag_addressed_text(documents: Sequence[ParsedDocument]) -> tuple[FieldCheck, ...]:
    """Each page in the pack whose text talks to the model, as a check that needs a person.

    The prompt tells Remy such text is data, and an 8B model follows it anyway. Rule 4 only catches
    an attack that puts one line behind several fields; this one is about the page itself, so it
    holds whatever Remy did with it.
    """
    return tuple(
        FieldCheck(ADDRESSED_FIELD, Verdict.ADDRESSED_TO_MODEL, match.span(), page, document.name)
        for document in documents
        for page, text in enumerate(document.pages, start=1)
        if (match := _ADDRESSED.search(text)) is not None
    )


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
