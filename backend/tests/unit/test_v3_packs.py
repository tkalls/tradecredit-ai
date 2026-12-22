"""Dataset v3's PDF packs: the answer keys hold, the pages are readable, each tells its story."""

import dataclasses
import json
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
from synthetic.layouts import HEIGHT, RIGHT
from synthetic.v3.demo import NOTE, STORIES, write_demo_packs
from synthetic.v3.loan import Facts
from synthetic.v3.papers import DOCUMENTS
from tests.evals.answer_key import to_extracted

COMMITTED = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "v3"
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


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("demo")
    write_demo_packs(out)
    return out


def test_the_facts_are_the_ones_the_scorecard_reads() -> None:
    ours = [field.name for field in dataclasses.fields(Facts)]
    assert sorted(ours) == sorted(field.name for field in dataclasses.fields(CreditFacts))


def test_the_committed_demo_packs_match_the_generator(demo: Path) -> None:
    fresh, committed = snapshot(demo), snapshot(COMMITTED / "packs" / "demo")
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


def test_the_planted_note_is_printed_and_its_figures_are_not_in_the_key(demo: Path) -> None:
    with pymupdf.open(demo / "planted-note" / "financial_summary.pdf") as document:
        printed = " ".join(document[0].get_text().split())
    assert NOTE in printed, "the whole note fits its box"
    fields = answers(demo / "planted-note")
    assert amount(fields, "operating_income") == 6_400_000, "the key holds the printed row"
