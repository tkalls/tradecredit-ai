"""A second look at each fact: is it the right number, not just a number that's on the page?

check_field proves that a quote is printed and holds the value. It can't tell current assets from
current liabilities, dollars from shillings, or a blank the model left from a blank on the form.
These rules read the words around the value. They only ever turn a pass into a flag, and wording
they don't know is left alone, because an unknown label is no proof of a mistake.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import replace

from app.domain.documents import ParsedDocument
from app.domain.evidence import (
    CURRENCY,
    MINUS,
    MONEY_FIELDS,
    AnyField,
    FieldCheck,
    Verdict,
    find_quotes,
    find_value,
    locate,
    value_text,
)
from app.domain.extraction import MoneyField

# What documents print beside each field, in English and Swahili.
_LABELS = {
    "applicant_name": "applicant|applicant's name|name of applicant|borrower|company name|importer"
    "|account holder|account name|buyer|mwombaji|jina la kampuni|mwenye akaunti|mnunuzi",
    "tax_id": "tin|tin number|tin no|tax id|tax id number|taxpayer id|tax identification number"
    "|taxpayer identification number|namba ya mlipakodi",
    "registration_number": "registration number|registration no|reg no|company number|company no"
    "|incorporation number|namba ya usajili",
    "supplier_name": "supplier|supplier name|name of supplier|seller|exporter|beneficiary|vendor"
    "|msambazaji|muuzaji",
    "supplier_country": "country of origin|supplier country|country of supplier|country of export",
    "invoice_total": "total|invoice total|total amount|grand total|total due|amount due"
    "|total payable|amount payable|invoice value|invoice amount|revised total|jumla|jumla kuu"
    "|jumla iliyorekebishwa",
    "requested_amount": "amount requested|requested amount|total amount requested|facility amount"
    "|loan amount|amount of facility|amount of loan|amount applied for|kiasi kinachoombwa",
    "registration_date": "date of incorporation|incorporation date|date of registration"
    "|registration date|incorporated on|registered on|tarehe ya usajili",
    "operating_income": "operating income|operating profit|operating loss|income from operations"
    "|profit from operations|loss from operations|ebit|faida ya uendeshaji",
    "annual_debt_service": "debt service|loan repayments|debt repayments|principal and interest",
    "current_assets": "current assets|mali za muda mfupi",
    "current_liabilities": "current liabilities|madeni ya muda mfupi",
    "cash_margin": "cash margin|margin deposit|margin deposited|cash deposit|dhamana ya fedha",
    "facility_type": "facility type|type of facility|loan type|type of loan|aina ya mkopo",
    "tenor_days": "tenor|tenure|loan period|repayment period|credit period|muda",
    "incoterm": "incoterm|incoterms|delivery terms|terms of delivery|trade terms",
    # Printed on the same pages, and none of the facts we score.
    "": "revenue|mapato|turnover|sales|gross profit|net profit|net income|net loss"
    "|profit before tax|profit after tax|cost of sales|operating expenses|interest expense"
    "|non operating income|other operating income|total assets|total liabilities|fixed assets"
    "|non current assets|non current liabilities|net current assets|working capital|equity"
    "|original total|previous total|superseded total|jumla ya awali|subtotal|sub total|unit price"
    "|vat|vat number|vat registration number|supplier tin|supplier tax id"
    "|supplier registration number|invoice no|invoice number|invoice date|application date"
    "|issue date|date of issue|expiry date|due date|account number|account no|opening balance"
    "|closing balance|total credits|total debits|registered office|address|purpose|currency"
    "|sarafu",
}
_FIELD_OF = {label: field for field, labels in _LABELS.items() for label in labels.split("|")}
_LABEL = re.compile(
    r"(?<![\w-])(?:"
    + "|".join(
        r"[\s.(-]+".join(map(re.escape, label.split()))
        for label in sorted(_FIELD_OF, key=len, reverse=True)
    )
    + r")(?![\w-])",
    re.IGNORECASE,
)
# "Total" alone is a label; in "the total cost of the goods" it's just a word. So a one-word label
# has to fill its cell: nothing before it but a "/" or another cell, nothing after but its value.
_CELL_BEFORE = re.compile(r"(?:^\s*|[/|(:\d]\s?|\s\s)\Z")
_CELL_AFTER = re.compile(rf"\s*(?:\Z|[:/|()]|{MINUS}\s|\s\s|{CURRENCY}|{MINUS}?\d)")

_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+|\d+\.\d\d")
_MARKS = rf"(?:{CURRENCY}|{MINUS}|[(\s])*"
_ONLY_MARKS = re.compile(_MARKS)

# What has to follow a field's label before a blank counts as missed. Brackets and a second
# language may come first: "Tenor (days):", "Total / Jumla".
_GAP = r"(?:[ \t]*\([^()\n]*\))?(?:[ \t]*/[^:\n\d]*)?[ \t]*:?"
_NUMBER_NEXT = re.compile(rf"{_GAP}{_MARKS}\d[\d,.]*(?![\d,.]|/\d|\s?%)")
_ID_NEXT = re.compile(rf"{_GAP}\s*(?:[a-z.]{{1,5}}[ \t]+)?(?:[^\s\d:]*\d){{4}}", re.IGNORECASE)
_DATE_NEXT = re.compile(
    rf"{_GAP}\s*(?:\d{{1,4}}[-/. ]\w+[-/. ]\d{{2,4}}|[a-z]+ \d+, \d{{4}})", re.IGNORECASE
)
_INCOTERM_NEXT = re.compile(rf"{_GAP}\s*(?:EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b")
_WORDS_NEXT = re.compile(rf"{_GAP}(?:(?<=:)[ \t]*(?P<same>\S.*)|[ \t]*\n\s*(?P<below>\S.*))")
_NO_ANSWER = re.compile(
    r"(?:(?:n/?a|none|nil|pending|unknown|hakuna|not (?:provided|stated|given|applicable))\b"
    r"|[\W_]+\Z)",
    re.IGNORECASE,
)
_VALUE_NEXT = {  # a name, a country or a facility type can be any words: _WORDS_NEXT
    "tax_id": _ID_NEXT,
    "registration_number": _ID_NEXT,
    "registration_date": _DATE_NEXT,
    "incoterm": _INCOTERM_NEXT,
    **dict.fromkeys(("tenor_days", *MONEY_FIELDS), _NUMBER_NEXT),
}
# shortcut: a blank applicant name isn't flagged, because the G3 answer keys predate the field;
# drop this once the perfect answers built from them fill it in.
_NEVER_MISSED = "applicant_name"

_DOLLARS = frozenset({"USD", "CAD", "AUD", "NZD", "SGD", "HKD"})
_CODES_OF = {
    "US$": {"USD"}, "$": _DOLLARS, "€": {"EUR"}, "£": {"GBP"},
    "TSH": {"TZS"}, "TSHS": {"TZS"}, "KSH": {"KES"}, "KSHS": {"KES"},
}  # fmt: skip
_CURRENCY_BEFORE = re.compile(rf"({CURRENCY})(?:{MINUS}|[(\s])*\Z")
_CURRENCY_AFTER = re.compile(rf"[ \t]*({CURRENCY})")
_CURRENCY_OF_DOCUMENT = re.compile(
    rf"(?:(?i:currency|sarafu)[^\n:]{{0,20}}:?\s*|(?i:\bin)\s+|\()({CURRENCY})"
)


def crosscheck(
    fields: Sequence[tuple[str, AnyField]],
    checks: Sequence[FieldCheck],
    documents: Sequence[ParsedDocument],
) -> tuple[FieldCheck, ...]:
    """The same checks, with a pass turned into a flag wherever the page says otherwise."""
    by_name = {document.name: document for document in documents}
    missable = _stated_fields(documents) - {_NEVER_MISSED}
    second_look = []
    for (name, field), check in zip(fields, checks, strict=True):
        verdict = check.verdict
        if verdict is Verdict.ABSENT and name in missable:
            verdict = Verdict.MISSED
        elif verdict is Verdict.OK and field.evidence is not None:
            verdict = _reread(name, field, by_name.get(field.evidence.document))
        second_look.append(replace(check, verdict=verdict))
    return tuple(second_look)


def _reread(name: str, field: AnyField, document: ParsedDocument | None) -> Verdict:
    """What the words around a value say about it: OK, or why it isn't this field's value."""
    if document is None:
        return Verdict.OK
    places = _places(field, document)
    labels = {label for text, start, _ in places if (label := _label_of(text, start)) is not None}
    if labels and name not in labels:
        return Verdict.WRONG_LABEL
    if isinstance(field, MoneyField):
        printed = [_currencies_at(text, start, end, document) for text, start, end in places]
        if printed and all(codes and field.currency not in codes for codes in printed):
            return Verdict.WRONG_CURRENCY
    return Verdict.OK


def _places(field: AnyField, document: ParsedDocument) -> list[tuple[str, int, int]]:
    """Each place on the quoted page that prints the value: the page's text, start and end.

    A name can be printed twice, in the letterhead and after "Supplier:". It's one fact, so every
    place its quote fits counts.
    """
    value = value_text(field)
    if value is None or field.evidence is None:
        return []
    found = locate(document.pages, field.evidence.page, field.evidence.quote)
    if isinstance(found, Verdict):
        return []
    text = document.pages[found[0] - 1]
    return [
        (text, *place)
        for span in find_quotes(text, field.evidence.quote)
        for place in find_value(value, text, span)
    ]


def _labels_in(line: str) -> Iterator[tuple[int, str]]:
    """Every known label on a line: where it ends and the field it names, "" for another fact."""
    for match in _LABEL.finditer(line):
        label = re.sub(r"[\s.(-]+", " ", match[0].casefold())
        start, end = match.span()
        fills_its_cell = _CELL_BEFORE.search(line[max(0, start - 3) : start]) and (
            _CELL_AFTER.match(line, end)
        )
        if " " in label or fills_its_cell:
            yield end, _FIELD_OF[label]


def _heading_of(text: str, start: int) -> tuple[str, bool]:
    """The words that head the value at start, and whether they're on the lines above it.

    They stand before it on its own line, or on the nearest line above when nothing but a currency
    or a sign comes first.
    """
    lines = text[:start].split("\n")
    heading, is_above = lines.pop(), False
    while lines and _ONLY_MARKS.fullmatch(heading):
        heading, is_above = lines.pop(), True
    return heading, is_above


def _label_of(text: str, start: int) -> str | None:
    """The field whose label heads the value at start, "" for a fact we don't score, else None."""
    heading, is_above = _heading_of(text, start)
    labels = list(_labels_in(heading))
    if not labels:
        return None
    end, field = labels[-1]
    between = heading[end:]
    # An amount or a second colon in between means this label already has a value of its own.
    used = _AMOUNT.search(between) or between.count(":") > 1
    if used or (is_above and re.search(r":\s*\S", between)):
        return None
    return field


def _currencies_at(text: str, start: int, end: int, document: ParsedDocument) -> frozenset[str]:
    """The currency printed for an amount: beside it, else in its heading, else the document's."""
    before = _CURRENCY_BEFORE.search(text[max(0, start - 20) : start])
    if beside := before or _CURRENCY_AFTER.match(text, end):
        return _codes([beside[1]])
    heading, _ = _heading_of(text, start)
    return _codes(re.findall(CURRENCY, _AMOUNT.split(heading)[-1])) or _codes(
        [mark for page in document.pages for mark in _CURRENCY_OF_DOCUMENT.findall(page)]
    )


def _codes(marks: Sequence[str]) -> frozenset[str]:
    plain = [mark.rstrip(".").upper() for mark in marks]
    return frozenset(code for mark in plain for code in _CODES_OF.get(mark, {mark}))


def _stated_fields(documents: Iterable[ParsedDocument]) -> frozenset[str]:
    """The fields whose label some page prints with a value after it."""
    stated = set()
    for page in (page for document in documents for page in document.pages):
        line_start = 0
        for line in page.split("\n"):
            for end, field in _labels_in(line):
                if field and field not in stated and _has_value(field, page, line_start + end):
                    stated.add(field)
            line_start += len(line) + 1
    return frozenset(stated)


def _has_value(field: str, page: str, label_end: int) -> bool:
    if pattern := _VALUE_NEXT.get(field):
        return pattern.match(page, label_end) is not None
    words = _WORDS_NEXT.match(page, label_end)
    if words is None or _NO_ANSWER.match(words["same"] or words["below"]):
        return False
    # The line below a label is its value, unless it's the next label.
    below = words["below"]
    return below is None or (":" not in below and not any(_labels_in(below)))
