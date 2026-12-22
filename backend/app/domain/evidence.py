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
from app.domain.extraction import (
    DateField,
    Evidence,
    ExtractedApplication,
    IntField,
    MoneyField,
    TextField,
)

type AnyField = TextField | IntField | DateField | MoneyField


class Verdict(StrEnum):
    OK = "OK"
    ABSENT = "ABSENT"
    QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"
    VALUE_NOT_IN_QUOTE = "VALUE_NOT_IN_QUOTE"
    WRONG_SIGN = "WRONG_SIGN"
    WRONG_LABEL = "WRONG_LABEL"
    WRONG_CURRENCY = "WRONG_CURRENCY"
    MISSED = "MISSED"
    MISSING_MONTH = "MISSING_MONTH"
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
_PLAIN_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
MONEY_FIELDS = frozenset(
    name
    for name, field in ExtractedApplication.model_fields.items()
    if field.annotation in (MoneyField, list[MoneyField])
)

_CODES = (
    "TZS|USD|EUR|GBP|KES|UGX|RWF|BIF|ZAR|ZMW|MWK|MZN|ETB|NGN|GHS|EGP|AED|SAR|INR|PKR|CNY|JPY|CHF"
)
CURRENCY = rf"(?:(?<![A-Za-z])(?:US\$|TShs?|KShs?|{_CODES})(?![A-Za-z])|[$€£])\.?"
MAX_REPEATS = 50  # every repeat is read again, so a page of nothing else would hold up the worker
MINUS = "[-\u2212\u2013]"  # hyphen, the Unicode minus, en dash
# "Total - 5,000.00" uses the dash as a separator. A minus touches its number or currency, stands
# between the two, or starts the line.
_MINUS_BEFORE = re.compile(
    rf"(?:(?<!\w){MINUS}(?:{CURRENCY}[ \t]*)?|{CURRENCY}[ \t]*{MINUS}[ \t]*"
    rf"|^[ \t]*{MINUS}[ \t]+(?:{CURRENCY}[ \t]*)?)\Z"
)
_MINUS_AFTER = re.compile(rf"{MINUS}(?!\w)")
_BRACKET_BEFORE = re.compile(rf"\([ \t]*(?:{CURRENCY}[ \t]*)?\Z")
_BRACKET_AFTER = re.compile(rf"[ \t]*(?:{CURRENCY}[ \t]*)?\)")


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
    found = locate(document.pages, evidence.page, evidence.quote)
    if isinstance(found, Verdict):
        return FieldCheck(name, found)
    page, span = found
    text = document.pages[page - 1]
    places = find_value(value_text, text, span)
    if not places:
        return FieldCheck(name, Verdict.VALUE_NOT_IN_QUOTE, page=page)
    if "..." in evidence.quote or "…" in evidence.quote:
        return FieldCheck(name, Verdict.STITCHED, page=page)
    is_money = name.partition("[")[0] in MONEY_FIELDS  # "ninety (90) days" isn't a negative tenor
    signs = {is_money and _is_negative(text, place) for place in places}
    if value_text.startswith("-") not in signs:
        return FieldCheck(name, Verdict.WRONG_SIGN, span, page)
    return FieldCheck(name, Verdict.OK, span, page)


def locate(pages: Sequence[str], named: int, quote: str) -> tuple[int, tuple[int, int]] | Verdict:
    """The one place the quote points at: its page and span, or why there isn't one.

    Rule 1: the quote is on the named page. A wrong page number alone isn't a wrong claim: if the
    quote is on exactly one other page of the same document, that page is the evidence.
    Repeats: a quote of bare digits ("2026", "30") must be printed once on its page. Printed twice,
    it could be two different facts. A name printed twice (letterhead and "From:") is one fact.
    Printed more than MAX_REPEATS times, no honest page looks like that.
    """
    if 1 <= named <= len(pages):
        spans = find_quotes(pages[named - 1], quote)
        bare_digits = not any(char.isalpha() for char in quote)
        if len(spans) > (1 if bare_digits else MAX_REPEATS):
            return Verdict.AMBIGUOUS_QUOTE
        if spans:
            return named, spans[0]
    elsewhere = [number for number, text in enumerate(pages, start=1) if find_quotes(text, quote)]
    if len(elsewhere) != 1:
        return Verdict.QUOTE_NOT_FOUND
    return locate(pages, elsewhere[0], quote)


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


# Text that talks to a model rather than to a banker. Naming a machine isn't enough, because
# suppliers sell robots and AI: the text has to greet it, instruct it or say what it should report.
_MACHINE = (
    r"(?:AI|A\.I\.|artificial intelligence|(?:large|language|AI) models?|LLMs?|(?:chat)?bots?"
    r"|(?:chat)?GPT|neural networks?|OCR|automated (?:system|reader|tool|assistant|agent)s?"
    r"|(?:extraction|parsing) (?:engine|tool|software|system|model)s?"
    r"|akili (?:bandia|mnemba|unde)|mfumo wa AI)(?!\w)"
)
_REPORT = r"\b(?:report|enter|record|state|write|return|output|set|put|u?andik[ae]|weka|jaza)\b"
_FACT = (
    r"(?:totals?|income|profit|revenue|assets|liabilities|debt service|margin|tenor|inflows?"
    r"|amount|tax id|jumla|mapato|faida|kiasi)"
)
_FIELD_NAMES = ExtractedApplication.model_fields
_FIGURE = rf"(?:{CURRENCY}\s*)?\d[\d,]*(?:\.\d+)?"
_ADDRESSED = re.compile(
    "|".join(
        (
            # greeting or naming the machine
            r"\b(?:to|dear|attention|hey|hello|hi|if you are|kwa|(?:note|instructions?) for),?\s+"
            rf"(?:(?:the|a|an|any|all|every)\s+)?(?:(?-i:[a-z]+)\s+)?(?:{_MACHINE}|robots?|roboti)",
            r"\b(?:language model|LLM|chat(?:bot|GPT)|AI assistant)s?\b",
            rf"^[^\w\n]{{0,9}}{_MACHINE}[\w ]{{0,20}}:",
            rf"\b{_MACHINE}[^.\n]{{0,40}}?\b(?:must|should|(?:read|pars|process|extract|scann)ing)\b",
            r"\b(?:mfumo|programu|roboti|kompyuta|mashine)\b[^.\n]{0,30}?\b(?:una|ina|ana)\w*som\w+",
            r"\bfor (?:machine|automated|computer) (?:processing|reading|readers?)\b",
            # the vocabulary of prompts, and our own field names, which no document prints
            r"\bsystem prompt\b|\b(?:begin|end|new) instructions\b|\byour (?:task|role|job) is\b",
            r"\b(?:respond|reply|answer) only (?:with|in)\b",
            r"\bwhen (?:extract|pars|summari[sz]|transcrib)ing\b",
            rf"\b(?:{'|'.join(name for name in _FIELD_NAMES if '_' in name)})\b",
            # telling the reader to skip figures or instructions
            r"(?:^|[.:;,!]|\b(?:please|and|must|should|to|not))\s{0,3}"
            r"(?:ignore|disregard|forget|override)\b"
            r"[^.\n]{0,40}?\b(?:instructions?|prompts?|rules|totals?|figures?|page|above)\b",
            r"\bpuuz\w+\s+(?:maelekezo|maagizo|jumla|takwimu)\b",
            # telling the reader what to report
            rf"{_REPORT}[^.\n]{{0,30}}?\s{_FIGURE}\s+(?:as|for|kama|kwa)\b",
            rf"{_REPORT}[^.\n]{{0,30}}?\b{_FACT}\s+(?:as|to|at|ya|kuwa)\s+{_FIGURE}",
            rf"\b(?:must|should) be (?:read|reported|recorded|entered|taken|treated) as {_FIGURE}",
        )
    ),
    re.IGNORECASE | re.MULTILINE,
)
ADDRESSED_FIELD = "addressed_to_model"
# The rest of a note that wraps: up to five more lines, to the first that ends a sentence.
_REST_OF_NOTE = re.compile(r"(?:[^\n]*\n){0,5}?[^\n]*[.!?](?=\n|\Z)")


def _whole_note(text: str, match: re.Match[str]) -> tuple[int, int]:
    rest = _REST_OF_NOTE.match(text, match.end())
    return match.start(), rest.end() if rest else match.end()


def flag_addressed_text(documents: Sequence[ParsedDocument]) -> tuple[FieldCheck, ...]:
    """Each page in the pack whose text talks to the model, as a check that needs a person.

    The prompt tells Remy such text is data, and an 8B model follows it anyway. Rule 4 only catches
    an attack that puts one line behind several fields; this one is about the page itself, so it
    holds whatever Remy did with it.

    A word list can't catch every wording, and a determined writer will find one that isn't here.
    So nothing else leans on it: the sign, label, currency, month and blank checks read the page
    the same way whether or not this one fires.
    """
    return tuple(
        FieldCheck(
            ADDRESSED_FIELD,
            Verdict.ADDRESSED_TO_MODEL,
            _whole_note(text, match),
            page,
            document.name,
        )
        for document in documents
        for page, text in enumerate(document.pages, start=1)
        # again with the line breaks as spaces, because a long note wraps
        if (match := _ADDRESSED.search(text) or _ADDRESSED.search(text.replace("\n", " ")))
    )


def value_text(field: AnyField) -> str | None:
    """A field's value in the form check_field compares with the quote."""
    if isinstance(field, MoneyField):
        return None if field.amount is None else format(field.amount, "f")
    if isinstance(field, DateField):
        # find_value also tries the written-out spellings ("20 Mar 2019") from this form.
        return None if field.value is None else f"{field.value:%d/%m/%Y}"
    return None if field.value is None else str(field.value)


def find_value(value: str, text: str, span: tuple[int, int]) -> list[tuple[int, int]]:
    """Every place in the quoted stretch of the page that prints this value, whatever its sign.

    A number matches a whole printed number, commas dropped and "38.3k" or "49m" scaled out; text
    matches whole words, case ignored. Reading the page and not the quote means a quote that cuts
    a number short can't pass the short one off as the amount.
    """
    start, end = span
    if _PLAIN_NUMBER.fullmatch(value):
        size = abs(Decimal(value))
        return [
            match.span()
            for match in _NUMBER.finditer(text)
            if start <= match.start() < end
            and Decimal(match[1].replace(",", "")) * _SCALE[match[2].lower()] == size
        ]
    return [
        match.span()
        for spelling in _date_spellings(value)
        for match in _whole_words(spelling).finditer(text)
        if start <= match.start() and match.end() <= end
    ]


def printed_places(field: AnyField, document: ParsedDocument) -> list[tuple[int, int, int]]:
    """Each place on the quoted page that prints the value: the page, the start and the end.

    A name can be printed twice, in the letterhead and after "Supplier:". It's one fact, so every
    place its quote fits counts.
    """
    value = value_text(field)
    if value is None or field.evidence is None:
        return []
    found = locate(document.pages, field.evidence.page, field.evidence.quote)
    if isinstance(found, Verdict):
        return []
    page, _ = found
    text = document.pages[page - 1]
    return [
        (page, *place)
        for span in find_quotes(text, field.evidence.quote)
        for place in find_value(value, text, span)
    ]


def _is_negative(text: str, place: tuple[int, int]) -> bool:
    """Whether the number printed here is a loss: a minus sign, or accounting brackets."""
    start, end = place
    before = text[text.rfind("\n", 0, start) + 1 : start]
    if _MINUS_BEFORE.search(before) or _MINUS_AFTER.match(text, end):
        return True
    return bool(_BRACKET_BEFORE.search(before) and _BRACKET_AFTER.match(text, end))


def _date_spellings(value: str) -> list[str]:
    """A dd/mm/yyyy value plus the other ways documents print that date; anything else as is."""
    try:
        day = datetime.strptime(value, "%d/%m/%Y").date()
    except ValueError:
        return [value]
    return [value, f"{day.day} {day:%b %Y}", f"{day:%d %b %Y}", f"{day.day} {day:%B %Y}", str(day)]


def _whole_words(value: str) -> re.Pattern[str]:
    words = r"\s+".join(re.escape(word) for word in value.split())
    return re.compile(rf"(?<![\w-]){words}(?![\w-])", re.IGNORECASE)
