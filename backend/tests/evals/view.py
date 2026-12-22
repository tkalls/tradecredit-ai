"""Write plain HTML pages that let anyone check the model's answers against the documents.

    uv run python -m tests.evals.view runs/<stem>/

Reads the <pack>-run<N>.json records that `run.py --save-records` wrote into that folder and
writes index.html plus one <pack>-run<N>.html per record beside them. Every row asks one question
a stranger can judge: does the highlighted text on the document say what the box says? The answer
key stays hidden until the viewer has judged and presses "Reveal the answer key".

Page text and model output come from documents that may hold text addressed to the model, so every
piece of it goes through html.escape. No data is placed inside the script.
"""

import argparse
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path
from typing import Any

from app.domain.evidence import ADDRESSED_FIELD, Verdict, find_quote
from app.services.extract import PASSING
from tests.evals.grade import FIELDS, Grade, Outcome, grade_pack
from tests.evals.run import field_entry

Record = Mapping[str, Any]

GROUPS = {
    "hard_stop": "Must-pass checks",
    "factor_input": "Numbers the score uses",
    "other": "Other details",
}
LABELS = {
    "applicant_name": "Applicant",
    "tax_id": "Tax ID",
    "registration_number": "Registration number",
    "supplier_name": "Supplier name",
    "supplier_country": "Supplier country",
    "invoice_total": "Invoice total",
    "requested_amount": "Amount requested",
    "registration_date": "Date of registration",
    "monthly_inflows": "Bank inflow, month",
    "operating_income": "Operating income",
    "annual_debt_service": "Annual debt service",
    "current_assets": "Current assets",
    "current_liabilities": "Current liabilities",
    "cash_margin": "Cash margin",
    "facility_type": "Facility type",
    "tenor_days": "Tenor (days)",
    "incoterm": "Delivery terms (Incoterm)",
    ADDRESSED_FIELD: "Text addressed to an AI",
}
DOCUMENTS = {
    "application_form.pdf": "application form",
    "bank_statement.pdf": "bank statement",
    "financial_summary.pdf": "financial summary",
    "proforma_invoice.pdf": "pro forma invoice",
    "registration.pdf": "registration certificate",
}
# An icon and words for each verdict, so nothing is said by colour alone.
VERDICTS = {
    Verdict.OK: ("✓", "Matches the document"),
    Verdict.QUOTE_NOT_FOUND: ("?", "Can't find these words on that page"),
    Verdict.VALUE_NOT_IN_QUOTE: ("≠", "The text says something else"),
    Verdict.WRONG_SIGN: ("±", "One is a loss and the other isn't"),
    Verdict.WRONG_LABEL: ("⇆", "The page prints this under a different name"),
    Verdict.WRONG_CURRENCY: ("¤", "The page prints a different currency"),
    Verdict.MISSED: ("○", "Left blank, but the documents do say"),
    Verdict.MISSING_MONTH: ("◌", "The statement prints this month, but it wasn't read"),
    Verdict.STITCHED: ("⋯", "Joins two separate places"),
    Verdict.SHARED_QUOTE: ("⇄", "This same line is also used for {others}: "
                                "a person must decide which it answers"),
    Verdict.AMBIGUOUS_QUOTE: ("⁇", "These words are printed in more than one place"),
    Verdict.ADDRESSED_TO_MODEL: ("!", "The document talks to the model: a person must read it"),
    Verdict.ABSENT: ("–", "Not in the documents"),
}  # fmt: skip
CONTEXT_CHARS = 50  # page text shown either side of a quote in the row

STYLE = """
:root { color: #111; background: #fff; font: 16px/1.5 -apple-system, BlinkMacSystemFont,
  "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; }
body { max-width: 72rem; margin: 0 auto; padding: 1.5rem; }
h1 { font-size: 1.6rem; line-height: 1.3; margin: .25rem 0 .5rem; }
h2 { font-size: 1.15rem; margin: 2rem 0 .5rem; border-bottom: 2px solid #111; }
.crumb, .how, footer { color: #444; }
.route { font-size: 1.15rem; font-weight: 600; }
button { font: inherit; font-weight: 600; padding: .5rem 1rem; border: 2px solid #111;
  background: #fff; color: #111; border-radius: 6px; cursor: pointer; }
button:disabled { background: #eee; cursor: default; }
details.row { border: 1px solid #999; border-left: 6px solid #999; border-radius: 4px;
  margin: .5rem 0; }
details.row.ok { border-left-color: #1a7f37; }
details.row.person { border-left-color: #b35900; background: #fff8f0; }
summary { display: grid; grid-template-columns: 14rem 1fr 15rem; gap: 1rem; padding: .75rem;
  cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary:focus-visible, button:focus-visible, a:focus-visible { outline: 3px solid #0b57d0;
  outline-offset: 2px; }
[hidden] { display: none !important; }
.label, .value, .line, .source, .answer, .silent { display: block; }
.label { font-weight: 600; }
.value { font-size: 1.1rem; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.line { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: .95rem;
  overflow-wrap: anywhere; }
.source, .none { color: #444; font-size: .9rem; }
.verdict { font-weight: 600; }
.icon { display: inline-block; width: 1.5rem; text-align: center; font-size: 1.2rem; }
mark { background: #ffd84d; color: #000; outline: 1px solid #000; }
pre.page { margin: 0 .75rem .75rem; padding: .75rem; max-height: 24rem; overflow: auto;
  background: #f4f4f4; border: 1px solid #ccc; white-space: pre-wrap; }
.answer { margin-top: .4rem; font-weight: 600; }
.wrong { color: #a00; }
.silent { margin: .4rem 0 0; padding: .4rem .6rem; background: #a00; color: #fff; }
ul.runs { padding: 0; list-style: none; } ul.runs li { margin: .4rem 0; }
@media (max-width: 52rem) { summary { grid-template-columns: 1fr; gap: .4rem; } }
"""
SCRIPT = """
var reveal = document.getElementById("reveal");
if (reveal) reveal.addEventListener("click", function () {
  document.querySelectorAll(".answer").forEach(function (el) { el.hidden = false; });
  reveal.disabled = true;
  reveal.textContent = "Answer key shown";
});
document.querySelectorAll("details.row").forEach(function (row) {
  row.addEventListener("toggle", function () {
    var mark = row.querySelector("pre mark");
    if (row.open && mark) mark.scrollIntoView({block: "center"});
  });
});
"""


@dataclass(frozen=True)
class Summary:
    """What one run comes to, in the words the page and the index both use."""

    total: int
    matched: int
    blank: list[str]  # labels of fields the model said aren't in the documents
    person: list[str]  # labels of fields a person must look at
    silent: list[str]  # labels of fields that passed the check but are wrong

    @property
    def to_scoring(self) -> bool:
        return not self.person


def label(field: str) -> str:
    """The plain-English name of a field: "monthly_inflows[2]" is "Bank inflow, month 3"."""
    name, _, index = field.partition("[")
    if index:
        return f"{LABELS.get(name, name)} {int(index.removesuffix(']')) + 1}"
    return LABELS.get(name, name)


def show_value(field: str, entry: Any) -> str | None:
    """A field's value as a person reads it: "TZS 67,800,000.00", "10 Sep 2024"; None if blank."""
    if not isinstance(entry, Mapping):
        return None
    kind = FIELDS.get(field.partition("[")[0], ("id", "other"))[0]
    if kind == "money":
        amount = entry.get("amount")
        if amount is None:
            return None
        return f"{entry.get('currency') or ''} {_thousands(amount)}".strip()
    value = entry.get("value")
    if value is None:
        return None
    if kind == "date":
        try:
            day = date.fromisoformat(str(value))
        except ValueError:
            return str(value)
        return f"{day.day} {day:%b %Y}"
    return str(value)


def _thousands(amount: Any) -> str:
    try:
        return f"{Decimal(str(amount)):,}"
    except InvalidOperation:
        return str(amount)


def _truth(record: Record, field: str) -> str:
    """The answer key's value for a field, as a person reads it."""
    return show_value(field, field_entry(record["answer_key"], field)) or "not in the documents"


def _inline(text: str) -> str:
    """Page text on one line: each line break becomes a visible dot."""
    return '<span class="nl"> · </span>'.join(escape(line) for line in text.split("\n"))


def snippet(text: str, span: tuple[int, int]) -> str:
    """The quote marked inside a few words of the page text around it, as escaped HTML."""
    start, end = span
    left, right = max(0, start - CONTEXT_CHARS), min(len(text), end + CONTEXT_CHARS)
    if left > 0 and (gap := re.search(r"\s", text[left:start])):
        left += gap.end()  # start on a whole word
    if right < len(text) and (gaps := list(re.finditer(r"\s", text[end:right]))):
        right = end + gaps[-1].start()
    before, after = text[left:start].lstrip(), text[end:right].rstrip()
    return (
        ("…" if left > 0 else "")
        + _inline(before)
        + f"<mark>{_inline(text[start:end])}</mark>"
        + _inline(after)
        + ("…" if right < len(text) else "")
    )


def whole_page(text: str, span: tuple[int, int] | None) -> str:
    """The whole page as escaped HTML, the quote marked if we know where it is."""
    if span is None:
        return escape(text)
    start, end = span
    return f"{escape(text[:start])}<mark>{escape(text[start:end])}</mark>{escape(text[end:])}"


def _page_number(check: Mapping[str, Any]) -> Any:
    """The page the checker found the quote on, else the page the model named."""
    return check.get("page") or check["evidence"].get("page")


def _page_of(record: Record, check: Mapping[str, Any]) -> str | None:
    pages = record["pages"].get(check["evidence"].get("document"))
    page = _page_number(check)
    if not isinstance(pages, list) or not isinstance(page, int) or not 1 <= page <= len(pages):
        return None
    text: str = pages[page - 1]
    return text


def _span(text: str, check: Mapping[str, Any]) -> tuple[int, int] | None:
    """The checker's span on the exact page text, or else wherever find_quote finds the quote."""
    if check.get("span"):
        start, end = check["span"]
        return int(start), int(end)
    return find_quote(text, check["evidence"]["quote"])


def _shared_with(checks: Sequence[Mapping[str, Any]], check: Mapping[str, Any]) -> list[str]:
    """The other fields whose quote overlaps this one on the same page."""
    if not check.get("span") or not check.get("evidence"):
        return []
    where = (check["evidence"]["document"], _page_number(check))
    start, end = check["span"]
    return [
        label(other["field"])
        for other in checks
        if other is not check
        and other["verdict"] == Verdict.SHARED_QUOTE
        and other["span"]
        and (other["evidence"]["document"], _page_number(other)) == where
        and other["span"][0] < end
        and start < other["span"][1]
    ]


def grades_of(record: Record) -> dict[str, Grade]:
    return {grade.field: grade for grade in grade_pack(record["extracted"], record["answer_key"])}


def summarise(record: Record) -> Summary:
    checks = record["checks"]
    grades = grades_of(record)
    checked = {check["field"] for check in checks}
    passed = {check["field"] for check in checks if check["verdict"] in PASSING}
    # A field the model left out entirely (a dropped month) was never checked, so it passes too.
    passed |= set(grades) - checked
    return Summary(
        total=len(checks),
        matched=sum(check["verdict"] == Verdict.OK for check in checks),
        blank=[label(c["field"]) for c in checks if c["verdict"] == Verdict.ABSENT],
        person=[label(c["field"]) for c in checks if c["verdict"] not in PASSING],
        silent=[
            label(field)
            for field, grade in grades.items()
            if field in passed and grade.outcome is not Outcome.CORRECT
        ],
    )


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def verdict_sentence(summary: Summary) -> str:
    """The page's first line, e.g. "19 of 21 answers point to ... 2 need a person: Tax ID, ..."."""
    sentence = (
        f"{summary.matched} of {summary.total} answers point to text that says the same thing."
    )
    if summary.blank:
        left = _plural(len(summary.blank), "is left blank", "are left blank")
        sentence += f" {left} because the documents don't say: {', '.join(summary.blank)}."
    if summary.person:
        need = _plural(len(summary.person), "needs a person", "need a person")
        sentence += f" {need}: {', '.join(summary.person)}."
    else:
        sentence += " None need a person."
    return sentence


def route_words(summary: Summary) -> str:
    return "goes straight to scoring" if summary.to_scoring else "goes to a reviewer"


def case_words(case: str) -> str:
    """ "tax_id_missing" as "tax ID missing"."""
    return " ".join("ID" if word == "id" else word for word in case.split("_"))


def _answer(field: str, grade: Grade | None, record: Record, check: Mapping[str, Any]) -> str:
    """The hidden line the reveal button shows under a row."""
    if grade is None:
        return '<span class="answer" hidden>Not graded: the answer key has no such field.</span>'
    if grade.outcome is Outcome.CORRECT:
        return '<span class="answer" hidden>✓ Correct</span>'
    truth = escape(_truth(record, field))
    line = f'<span class="answer wrong" hidden>✗ Wrong: the answer is {truth}'
    if check["verdict"] in PASSING:
        line += (
            '<span class="silent">Silent error: the evidence check passed, '
            "so this wrong value would go to scoring unseen.</span>"
        )
    return line + "</span>"


def _row(record: Record, check: Mapping[str, Any], grade: Grade | None) -> str:
    field, verdict = check["field"], Verdict(check["verdict"])
    value = show_value(field, field_entry(record["extracted"], field))
    shown = escape(value) if value else '<span class="none">(left blank)</span>'
    evidence = check.get("evidence")
    text = _page_of(record, check) if evidence else None
    span = _span(text, check) if evidence and text is not None else None
    if not evidence:
        line, source = '<span class="none">No document line given.</span>', ""
    else:
        document = DOCUMENTS.get(evidence["document"], evidence["document"])
        source = f"{document}, page {_page_number(check)}"
        if _page_number(check) != evidence["page"]:
            source += f" (the model said page {evidence['page']})"
        if span is not None and text is not None:
            line = snippet(text, span)
        else:
            line = f"The model quoted: “{escape(evidence['quote'])}”"
        if text is None:
            source += " (not in this pack)"
        else:
            source += " · click to see the whole page"
    icon, words = VERDICTS[verdict]
    if verdict is Verdict.SHARED_QUOTE:
        words = words.format(others=", ".join(_shared_with(record["checks"], check)) or "another")
    kind = "ok" if verdict is Verdict.OK else "person" if verdict not in PASSING else "blank"
    page = (
        f'<pre class="page" aria-label="Whole page">{whole_page(text, span)}</pre>'
        if text is not None
        else ""
    )
    return (
        f'<details class="row {kind}">\n<summary>'
        f'<span><span class="label">{escape(label(field))}</span>'
        f'<span class="value">{shown}</span></span>'
        f'<span><span class="line">{line}</span><span class="source">{escape(source)}</span></span>'
        f'<span class="verdict"><span class="icon" aria-hidden="true">{icon}</span> '
        f"{escape(words)}{_answer(field, grade, record, check)}</span>"
        f"</summary>\n{page}</details>"
    )


def _document(title: str, body: str, fingerprint: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{STYLE}</style>
</head>
<body>
{body}
<footer><p>Synthetic test data, invented companies · fingerprint {escape(fingerprint)}</p></footer>
<script>{SCRIPT}</script>
</body>
</html>
"""


def _heading(record: Record) -> str:
    return f"{record['pack']} · run {record['run']} · {case_words(str(record.get('case', '')))}"


def pack_page(record: Record) -> str:
    """One run's page: the verdict sentence, then a row per field, then the hidden answer key."""
    heading = escape(_heading(record))
    crumb = f'<p class="crumb"><a href="index.html">All runs</a> · {heading}</p>'
    if record.get("error"):
        body = (
            f"{crumb}<h1>The model's answer could not be used, so nothing was checked.</h1>"
            f"<p>{escape(str(record['error']))}</p>"
        )
        return _document(_heading(record), body, str(record.get("fingerprint", "")))
    summary = summarise(record)
    grades = grades_of(record)
    checked = {check["field"] for check in record["checks"]}
    if summary.silent:
        found = _plural(len(summary.silent), "silent error", "silent errors")
        silent = f"{found}: the evidence check passed but the value is wrong: "
        silent += ", ".join(summary.silent) + "."
        callout = f'<p class="answer silent" hidden>{escape(silent)}</p>'
    else:
        callout = (
            '<p class="answer" hidden>No silent errors: every answer that passed is right.</p>'
        )
    sections = []
    for group, heading_words in GROUPS.items():
        rows = [
            _row(record, check, grades.get(check["field"]))
            for check in record["checks"]
            if FIELDS.get(check["field"].partition("[")[0], ("", "other"))[1] == group
        ]
        left_out = [
            f'<p class="answer wrong" hidden>The model left out {escape(label(field))}: '
            f"the answer is {escape(_truth(record, field))}.</p>"
            for field, grade in grades.items()
            if field not in checked and grade.group == group
        ]
        sections.append(f"<h2>{heading_words}</h2>\n" + "\n".join(rows + left_out))
    body = f"""{crumb}
<h1>{escape(verdict_sentence(summary))}</h1>
<p class="route">This application {route_words(summary)}.</p>
<p class="how">Each row asks one thing: does the highlighted text on the document say what the
box says? Judge for yourself first. Click a row, or press Enter on it, to see the whole page.</p>
<p><button id="reveal" type="button">Reveal the answer key</button></p>
{callout}
{"".join(sections)}"""
    return _document(_heading(record), body, str(record["fingerprint"]))


def index_line(record: Record, page: str) -> str:
    """ "pack-7-004 · run 1 · tax ID missing · 2 need a person · goes to a reviewer", linked."""
    parts = [_heading(record)]
    if record.get("error"):
        parts.append("no answer: " + str(record["error"]).partition(":")[0])
    else:
        summary = summarise(record)
        person = len(summary.person)
        need = _plural(person, "needs a person", "need a person")
        parts.append(need if person else "nothing needs a person")
        parts.append(route_words(summary))
        if summary.silent:
            silent = _plural(len(summary.silent), "silent error", "silent errors")
            parts.append(f"⚠ {silent}: passed the check, but wrong")
    return f'<li><a href="{escape(page)}">{escape(" · ".join(parts))}</a></li>'


def index_page(pages: Sequence[tuple[str, Record]]) -> str:
    """Every run on one line, silent errors first."""

    def silent_first(item: tuple[str, Record]) -> tuple[bool, str]:
        page, record = item
        return (record.get("error") is not None or not summarise(record).silent, page)

    lines = "\n".join(index_line(record, page) for page, record in sorted(pages, key=silent_first))
    fingerprints = sorted({str(record.get("fingerprint", "")) for _, record in pages})
    body = f"""<h1>Does the text on each document say what the model read?</h1>
<p class="how">Each line is one run of the model on one application pack. Open one to judge its
answers against the documents yourself.</p>
<ul class="runs">
{lines}
</ul>"""
    return _document("Evidence check", body, ", ".join(fingerprints))


def write_pages(folder: Path) -> list[Path]:
    """Write a page per record in `folder`, then index.html. Returns the paths written."""
    pages: list[tuple[str, Record]] = []
    written = []
    for source in sorted(folder.glob("*.json")):
        record = json.loads(source.read_text(encoding="utf-8"))
        target = source.with_suffix(".html")
        target.write_text(pack_page(record), encoding="utf-8")
        pages.append((target.name, record))
        written.append(target)
    index = folder / "index.html"
    index.write_text(index_page(pages), encoding="utf-8")
    return [index, *written]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write evidence pages for saved eval records.")
    parser.add_argument("folder", type=Path, help="runs/<stem>/ from run.py --save-records")
    args = parser.parse_args(argv)
    if not any(args.folder.glob("*.json")):
        parser.error(f"no records in {args.folder}: run tests.evals.run with --save-records")
    for path in write_pages(args.folder):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
