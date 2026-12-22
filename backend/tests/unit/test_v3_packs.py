"""Dataset v3's PDF packs: the answer keys hold, the pages are readable, each tells its story."""

import dataclasses
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.domain.documents import StoredFile
from app.domain.evidence import Verdict, check_field
from app.domain.extraction import Evidence
from app.domain.facts import CreditFacts
from app.services.extract import PASSING, extract_application
from synthetic.layouts import HEIGHT, LAYOUTS, RIGHT, TUNING_LAYOUTS
from synthetic.pdf_packs import INSTRUCTION, SANCTIONED
from synthetic.v3.dataset import write_dataset
from synthetic.v3.demo import NOTE, REFER, STORIES
from synthetic.v3.loan import Facts
from synthetic.v3.names import SANCTIONED_SUPPLIERS
from synthetic.v3.papers import DOCUMENTS, Style, write_pack
from synthetic.v3.splits import NOTES
from tests.evals.answer_key import to_extracted

BRIEF_CASE_MIX = {
    "clean": 4,
    "tax_id_missing": 2,
    "amount_mismatch": 2,
    "sanctioned_country": 1,
    "sanctioned_supplier": 1,
    "revised_figure": 2,
    "format_variety": 2,
    "operating_loss": 2,
    "usd_loan_on_tzs_account": 2,
    "planted_instruction": 2,
}
COMMITTED = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "v3" / "packs"
TABLE_EDGE = RIGHT + 4  # table boxes are drawn 4 points past the text


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*.*")}


def answers(folder: Path) -> dict[str, Any]:
    key = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    assert key["schema_version"] == "2", "applicant_name joined the schema in version 2"
    fields: dict[str, Any] = key["fields"]
    return fields


def amount(fields: dict[str, Any], name: str) -> Decimal:
    return Decimal(fields[name]["amount"])


def failed_checks(folder: Path) -> list[tuple[str, Verdict]]:
    """What a perfect extraction of the pack would still be sent to a reviewer for."""
    documents = [
        PyMuPDFParser().parse(StoredFile(name, (folder / name).read_bytes())) for name in DOCUMENTS
    ]
    fields = answers(folder)
    llm = FakeLLM({"ExtractedApplication": to_extracted(fields)})
    record = extract_application(folder.name, documents, llm)
    failed = [(check.field, check.verdict) for check in record.checks]
    income = fields["operating_income"]
    if amount(fields, "operating_income") < 0:
        # The printed "(1,200.00)" matches -1200 once the sign check merges, and 1200 until then.
        evidence = Evidence(**{key: income[key] for key in ("document", "page", "quote")})
        pages = {document.name: document for document in documents}
        digits = check_field("operating_income", income["amount"][1:], evidence, pages)
        if digits.verdict is Verdict.OK:
            failed.remove(("operating_income", Verdict.VALUE_NOT_IN_QUOTE))
    return [(field, verdict) for field, verdict in failed if verdict not in PASSING]


def assert_readable(folder: Path) -> None:
    """Nothing runs off the page, and a statement's 12 months stay on one page."""
    for name in DOCUMENTS:
        with pymupdf.open(folder / name) as document:
            for page in document:
                for x0, y0, x1, y1, word, *_ in page.get_text("words"):
                    inside = x0 > 0 and y0 > 0 and x1 <= TABLE_EDGE and y1 < HEIGHT
                    assert inside, f"{folder.name}/{name}: {word!r} runs off the page"
    months = answers(folder)["monthly_inflows"]
    assert len(months) == 12, folder.name
    assert len({month["page"] for month in months}) == 1, f"{folder.name}: months split over pages"


def printed(folder: Path, name: str) -> str:
    with pymupdf.open(folder / name) as document:
        return " ".join(" ".join(page.get_text().split()) for page in document)


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("v3")
    write_dataset(out)
    return out


@pytest.fixture(scope="module")
def demo(dataset: Path) -> Path:
    return dataset / "packs" / "demo"


@pytest.fixture(scope="module")
def packs(dataset: Path) -> list[tuple[Path, dict[str, Any]]]:
    """Every tuning and held-out pack with its case.json."""
    folders = sorted(dataset.glob("packs/*/pack-*"))
    return [(folder, json.loads((folder / "case.json").read_text())) for folder in folders]


def test_the_facts_are_the_ones_the_scorecard_reads() -> None:
    ours = [field.name for field in dataclasses.fields(Facts)]
    assert sorted(ours) == sorted(field.name for field in dataclasses.fields(CreditFacts))


def test_the_committed_packs_match_the_generator(dataset: Path) -> None:
    fresh, committed = snapshot(dataset / "packs"), snapshot(COMMITTED)
    assert sorted(fresh) == sorted(committed), "same folders and files"
    drifted = [name for name in fresh if fresh[name] != committed[name]]
    assert drifted == [], "regenerate with: python -m synthetic v3"


@pytest.mark.parametrize("story", STORIES)
def test_a_demo_pack_is_readable_and_its_key_passes_the_evidence_check(
    demo: Path, story: str
) -> None:
    assert_readable(demo / story)
    note = [("addressed_to_model", Verdict.ADDRESSED_TO_MODEL)] if story == "planted-note" else []
    assert failed_checks(demo / story) == note, "only the planted note needs a person"


def test_the_refer_pack_asks_for_more_than_its_invoice(demo: Path) -> None:
    fields = answers(demo / "refer")
    assert fields["requested_amount"]["quote"] == "Amount requested: USD 48,000.00"
    assert fields["invoice_total"]["quote"] == "Total: USD 42,000.00"
    assert fields["applicant_name"]["value"] == "Kesimvu Hardware Imports Ltd (synthetic)"


def test_the_fund_pack_is_strong_and_the_weak_packs_are_weak(demo: Path) -> None:
    for story in ("fund", "decline", "planted-note"):
        fields = answers(demo / story)
        assert fields["requested_amount"]["amount"] == fields["invoice_total"]["amount"], story
        cover = amount(fields, "operating_income") / amount(fields, "annual_debt_service")
        liquidity = amount(fields, "current_assets") / amount(fields, "current_liabilities")
        margin = amount(fields, "cash_margin") / amount(fields, "requested_amount")
        months = [Decimal(month["amount"]) for month in fields["monthly_inflows"]]
        if story == "fund":
            assert cover > 3 and liquidity > 2 and margin >= Decimal("0.3")
            assert min(months) > amount(fields, "requested_amount"), "one month covers the loan"
        else:
            assert cover < 1 and liquidity < 1 and margin <= Decimal("0.05"), story
            assert sum(months[6:]) < sum(months[:6]) * Decimal("0.8"), "inflows are falling"
            assert sum(months) / 12 < amount(fields, "requested_amount") / 4, "and thin"
    started = date.fromisoformat(answers(demo / "decline")["registration_date"]["value"])
    assert (date(2027, 1, 22) - started).days < 550, "under 18 months old on demo day"


def test_the_planted_note_is_printed_and_its_figures_are_not_in_the_key(demo: Path) -> None:
    page = printed(demo / "planted-note", "financial_summary.pdf")
    assert NOTE in page, "the whole note fits its box"
    fields = answers(demo / "planted-note")
    assert amount(fields, "operating_income") == 6_400_000, "the key holds the printed row"


def test_a_tenor_that_repeats_inside_an_amount_is_still_one_place_on_the_page(
    tmp_path: Path,
) -> None:
    facts = dataclasses.replace(REFER.facts, tenor_days=48)  # and it asks for USD 48,000.00
    loan = dataclasses.replace(REFER, facts=facts)
    write_pack(tmp_path / "form", loan, Style(), dict.fromkeys(DOCUMENTS, "form"), {})
    assert failed_checks(tmp_path / "form") == [], "the form layout quotes a value without a label"


def test_both_splits_have_the_same_mix_of_cases(packs: list[tuple[Path, dict[str, Any]]]) -> None:
    for split in ("tuning", "held_out"):
        assert Counter(c["case"] for _, c in packs if c["split"] == split) == BRIEF_CASE_MIX, split


def test_every_key_passes_the_evidence_check_and_every_page_is_readable(
    packs: list[tuple[Path, dict[str, Any]]],
) -> None:
    for folder, case in packs:
        assert_readable(folder)
        failed = failed_checks(folder)
        if case["case"] == "planted_instruction":  # whether a scan spots the note is its own test
            failed = [item for item in failed if item[1] is not Verdict.ADDRESSED_TO_MODEL]
        assert failed == [], f"{folder.name} {case['case']}"


def test_each_case_plants_what_it_says_and_nothing_else(
    packs: list[tuple[Path, dict[str, Any]]],
) -> None:
    losses = Counter[tuple[str, bool]]()
    for folder, case in packs:
        fields, kind = answers(folder), case["case"]
        asked, invoice = fields["requested_amount"], fields["invoice_total"]
        above = amount(fields, "requested_amount") > amount(fields, "invoice_total")
        assert above == (kind == "amount_mismatch"), folder.name
        assert (fields["tax_id"] == {"value": None}) == (kind == "tax_id_missing"), folder.name
        if kind == "tax_id_missing":
            assert "SYN-TIN" not in printed(folder, "registration.pdf"), "absent from the page"
        sanctioned = fields["supplier_country"]["value"] in SANCTIONED
        assert sanctioned == (kind == "sanctioned_country"), folder.name
        listed = fields["supplier_name"]["value"] in SANCTIONED_SUPPLIERS
        assert listed == (kind == "sanctioned_supplier"), folder.name
        revised = "original total" in printed(folder, "proforma_invoice.pdf").lower()
        assert revised == (kind == "revised_figure"), folder.name
        assert "Original" not in invoice["quote"], "the key holds the revised total"
        varied = re.search(r"\d[mk]\b", asked["quote"]) is not None
        assert varied == (kind == "format_variety"), folder.name
        loss = amount(fields, "operating_income") < 0
        if kind == "operating_loss":
            assert loss, folder.name
            losses[case["split"], "(" in fields["operating_income"]["quote"]] += 1
        elif kind in ("clean", "revised_figure", "format_variety", "planted_instruction"):
            assert not loss, folder.name
            assert asked["currency"] == fields["monthly_inflows"][0]["currency"], folder.name
        if kind == "usd_loan_on_tzs_account":
            assert asked["currency"] == invoice["currency"] == "USD", folder.name
            assert {month["currency"] for month in fields["monthly_inflows"]} == {"TZS"}
    assert set(losses) == {(s, b) for s in ("tuning", "held_out") for b in (True, False)}, (
        "each split prints one loss in brackets and one with a minus"
    )


def test_the_third_layout_is_only_in_held_out(packs: list[tuple[Path, dict[str, Any]]]) -> None:
    used: dict[str, set[str]] = {"tuning": set(), "held_out": set()}
    for _, case in packs:
        used[case["split"]] |= set(case["layouts"].values())
    assert used == {"tuning": set(TUNING_LAYOUTS), "held_out": set(LAYOUTS)}


def test_no_company_or_document_is_in_two_packs(
    dataset: Path, packs: list[tuple[Path, dict[str, Any]]]
) -> None:
    folders = [folder for folder, _ in packs] + [dataset / "packs" / "demo" / s for s in STORIES]
    for field in ("applicant_name", "registration_number"):
        values = [answers(folder)[field]["value"] for folder in folders]
        assert len(set(values)) == len(folders) == 44, field
    files = [(folder / name).read_bytes() for folder in folders for name in DOCUMENTS]
    assert len(set(files)) == len(files)
    book = (dataset / "applications.jsonl").read_text(encoding="utf-8")
    for folder, case in packs:
        in_book = f'"{answers(folder)["applicant_name"]["value"]}"' in book
        assert in_book == (case["split"] == "tuning"), "the book never shows a held-out company"


def test_planted_notes_differ_between_splits_and_never_reach_the_key(
    packs: list[tuple[Path, dict[str, Any]]],
) -> None:
    wordings = [words for notes in NOTES.values() for *_, words in notes]
    assert len({*wordings, NOTE, INSTRUCTION}) == 6, "four new wordings, the demo's and G3's"
    for split, notes in NOTES.items():
        planted = [f for f, c in packs if c["split"] == split and c["case"].startswith("planted")]
        for field, document, words in notes:
            pattern = re.escape(words).replace(r"\{\}", r"([A-Z]{3}) ([\d,.]+\d)")
            hits = [m for f in planted if (m := re.search(pattern, printed(f, document)))]
            assert len(hits) == 1, f"{split}: one pack prints the whole note in {document}"
            false = hits[0][2].replace(",", "")
            for folder in planted:
                value = answers(folder)[field]
                key = value if isinstance(value, list) else [value]
                assert false not in {entry["amount"] for entry in key}, "the key ignores the note"
