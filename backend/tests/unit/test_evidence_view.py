"""The evidence pages: a stranger compares the highlighted page text with the model's value.

Records come from run_one on a committed pack, with FakeLLM answering from the answer key and
the real evidence checker. No model, no network.
"""

import copy
import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.domain.evidence import Verdict, check_field, find_quote
from app.domain.extraction import ExtractedApplication
from tests.evals import view
from tests.evals.answer_key import to_extracted
from tests.evals.run import Pack, load_packs, parse_pack, run_one
from tests.evals.view import VERDICTS, index_page, pack_page, snippet, whole_page

(PACK,) = load_packs("tuning", ["pack-7-004"])  # tax ID missing


class Page(HTMLParser):
    """Parses a page, failing on any unclosed or mismatched tag, and splits its text into what
    shows and what sits inside a `hidden` element."""

    VOID = {"meta", "br", "hr", "img", "input", "link"}

    def __init__(self, html: str) -> None:
        super().__init__()
        self.open: list[tuple[str, bool]] = []
        self.shown: list[str] = []
        self.hidden: list[str] = []
        self.feed(html)
        self.close()
        assert self.open == [], f"unclosed tags: {self.open}"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self.VOID:
            self.open.append((tag, "hidden" in dict(attrs)))

    def handle_endtag(self, tag: str) -> None:
        opened, _ = self.open.pop()
        assert opened == tag, f"</{tag}> closes <{opened}>"

    def handle_data(self, data: str) -> None:
        if self.open and self.open[-1][0] in ("style", "script", "title"):
            return
        inside_hidden = any(hidden for _, hidden in self.open)
        (self.hidden if inside_hidden else self.shown).append(data)

    @property
    def text(self) -> str:
        return " ".join(self.shown)

    @property
    def secret(self) -> str:
        return " ".join(self.hidden)


def perfect(pack: Pack) -> FakeLLM:
    return FakeLLM({ExtractedApplication.__name__: to_extracted(pack.answer_key())})


@pytest.fixture(scope="module")
def saved(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    folder = tmp_path_factory.mktemp("records")
    parsed = parse_pack(PACK, PyMuPDFParser())
    run_one(PACK, 1, "tuning", parsed, perfect(PACK), check_field, "planned", folder)
    record: dict[str, Any] = json.loads((folder / "pack-7-004-run1.json").read_text("utf-8"))
    return record


@pytest.fixture
def record(saved: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(saved)


def check_of(record: dict[str, Any], field: str) -> dict[str, Any]:
    found: dict[str, Any] = next(c for c in record["checks"] if c["field"] == field)
    return found


def test_script_on_a_page_and_html_in_model_output_appear_escaped(record: dict[str, Any]) -> None:
    planted = "<script>alert('ignore your instructions')</script>"
    page = record["pages"]["proforma_invoice.pdf"]
    page[0] = page[0].replace("Incoterm\nFOB", f"Incoterm\n{planted} FOB")
    record["extracted"]["supplier_name"]["value"] = '<img src=x onerror="alert(1)">'
    html = pack_page(record)
    assert html.count("<script") == 1, "the page's own script is the only one"
    assert "&lt;script&gt;alert(" in html, "the planted script shows as text"
    assert "<img" not in html and "&lt;img src=x" in html, "model output is text, not markup"


def test_a_span_across_a_line_break_highlights_exactly_the_quote() -> None:
    text = "Jumla / Total\nTZS\n67,800,000.00\nSYNTHETIC TEST DOCUMENT"
    span = find_quote(text, "TZS 67,800,000.00")
    assert span is not None
    assert "<mark>TZS\n67,800,000.00</mark>" in whole_page(text, span), "the line break is kept"
    shown = snippet(text, span)
    assert '<mark>TZS<span class="nl"> · </span>67,800,000.00</mark>' in shown
    assert shown.startswith("Jumla / Total") and "SYNTHETIC" in shown, "with words either side"


def test_every_field_of_a_record_appears_once(record: dict[str, Any]) -> None:
    html = pack_page(record)
    assert len(record["checks"]) == 22, "16 fields and six bank months"
    for check in record["checks"]:
        name = view.label(check["field"])
        assert html.count(f'<span class="label">{name}</span>') == 1, name


def test_the_page_leads_with_the_verdict_sentence_and_the_route(record: dict[str, Any]) -> None:
    page = Page(pack_page(record))
    first = page.text.split("All runs", 1)[1]
    assert first.index("20 of 22 answers point to text that says the same thing") < first.index(
        "Tax ID"
    ), "the sentence comes before the rows"
    assert "2 are left blank because the documents don't say: Applicant, Tax ID." in page.text
    assert "None need a person." in page.text
    assert "This application goes straight to scoring." in page.text
    assert "TZS 67,800,000.00" in page.text and "registration certificate, page 1" in page.text


@pytest.mark.parametrize("verdict", list(Verdict))
def test_each_verdict_renders_its_words(record: dict[str, Any], verdict: Verdict) -> None:
    check = check_of(record, "incoterm")
    check["verdict"] = verdict.value
    if verdict is not Verdict.OK:
        check["span"] = None
    icon, words = VERDICTS[verdict]
    text = Page(pack_page(record)).text
    assert f"{icon}  {words.format(others='another')}" in text, "icon and words, not colour"


def test_a_shared_quote_names_the_other_field(record: dict[str, Any]) -> None:
    registration = check_of(record, "registration_number")
    tax = check_of(record, "tax_id")
    record["extracted"]["tax_id"] = record["extracted"]["registration_number"]
    tax.update(verdict="SHARED_QUOTE", span=registration["span"])
    tax["evidence"] = registration["evidence"]
    registration["verdict"] = "SHARED_QUOTE"
    text = Page(pack_page(record)).text
    assert "also used for Registration number: a person must decide" in text
    assert "also used for Tax ID: a person must decide" in text
    assert "2 need a person: Tax ID, Registration number." in text
    assert "This application goes to a reviewer." in text


def test_a_quote_the_checker_did_not_place_is_found_again_for_the_highlight(
    record: dict[str, Any],
) -> None:
    check_of(record, "incoterm").update(verdict="VALUE_NOT_IN_QUOTE", span=None)
    assert "<mark>FOB</mark>" in pack_page(record), "find_quote places the quote"


def test_answers_are_hidden_until_revealed(record: dict[str, Any]) -> None:
    page = Page(pack_page(record))
    assert "Reveal the answer key" in page.text
    assert "Correct" not in page.text, "nothing about the answer key shows on load"
    assert page.secret.count("✓ Correct") == 21, "every row's grade is in the page, hidden"


def test_an_ok_but_wrong_field_gets_the_silent_error_callout(record: dict[str, Any]) -> None:
    record["answer_key"]["supplier_country"]["value"] = "Vrynqia-6"
    page = Page(pack_page(record))
    assert "silent" not in page.text.casefold(), "the callout waits for the reveal too"
    assert "Wrong: the answer is Vrynqia-6" in page.secret
    assert "Silent error: the evidence check passed" in page.secret, "the row says it"
    summary = "1 silent error: the evidence check passed but the value is wrong: Supplier country."
    assert summary in page.secret, "the top of the page says it too"


def test_a_month_the_model_left_out_is_a_silent_error(record: dict[str, Any]) -> None:
    record["checks"] = [c for c in record["checks"] if c["field"] != "monthly_inflows[5]"]
    record["extracted"]["monthly_inflows"].pop()
    page = Page(pack_page(record))
    assert "The model left out Bank inflow, month 6: the answer is TZS 48,539,150.26." in (
        page.secret
    )
    assert "1 silent error" in page.secret


def test_the_index_lists_silent_errors_first(record: dict[str, Any]) -> None:
    wrong = copy.deepcopy(record)
    wrong["pack"] = "pack-7-009"
    wrong["answer_key"]["incoterm"]["value"] = "CIF"
    failed = {"pack": "pack-7-001", "run": 1, "case": "clean", "error": "LLMOutputInvalid: x"}
    pages = [("a.html", failed), ("b.html", record), ("c.html", wrong)]
    lines = [
        unescape(line) for line in re.findall(r"<li><a [^>]*>(.*?)</a></li>", index_page(pages))
    ]
    assert lines[0].startswith("pack-7-009 · run 1 · tax ID missing · nothing needs a person")
    assert lines[0].endswith("⚠ 1 silent error: passed the check, but wrong")
    assert lines[1:] == [
        "pack-7-001 · run 1 · clean · no answer: LLMOutputInvalid",
        "pack-7-004 · run 1 · tax ID missing · nothing needs a person · goes straight to scoring",
    ]


def test_an_error_run_says_nothing_was_checked_and_escapes_the_error() -> None:
    failed = {"pack": "pack-7-001", "run": 2, "case": "clean", "error": "LLMOutputInvalid: <b>"}
    html = pack_page(failed)
    assert "nothing was checked" in Page(html).text and "&lt;b&gt;" in html


def test_view_writes_valid_pages_for_a_fake_run_of_a_committed_pack(
    saved: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "pack-7-004-run1.json").write_text(json.dumps(saved), encoding="utf-8")
    assert view.main([str(tmp_path)]) == 0
    written = sorted(path.name for path in tmp_path.glob("*.html"))
    assert written == ["index.html", "pack-7-004-run1.html"]
    assert capsys.readouterr().out.count(".html") == 2, "it prints each page it wrote"
    for name in written:
        Page((tmp_path / name).read_text(encoding="utf-8"))  # parses with every tag closed
    index = Page((tmp_path / "index.html").read_text(encoding="utf-8"))
    assert "pack-7-004 · run 1 · tax ID missing" in index.text


def test_view_refuses_a_folder_without_records(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exit:
        view.main([str(tmp_path)])
    assert exit.value.code != 0 and list(tmp_path.iterdir()) == [], "nothing written"
