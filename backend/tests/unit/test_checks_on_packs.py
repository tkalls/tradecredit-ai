"""Both rounds of checks on the committed packs: right answers pass, swapped answers don't."""

import itertools

import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.domain.documents import ParsedDocument
from app.domain.extraction import ExtractedApplication
from app.services.extract import PASSING, extract_application
from tests.evals.answer_key import to_extracted
from tests.evals.run import Pack, load_packs, parse_pack

PACKS = [*load_packs("tuning"), *load_packs("held_out")]
SAME_KIND = (
    ("tax_id", "registration_number"),
    ("supplier_name", "supplier_country", "facility_type", "incoterm"),
    (
        "requested_amount",
        "invoice_total",
        "operating_income",
        "annual_debt_service",
        "current_assets",
        "current_liabilities",
        "cash_margin",
    ),
)


def flagged(answer: ExtractedApplication, documents: list[ParsedDocument]) -> dict[str, str]:
    record = extract_application("a", documents, FakeLLM({"ExtractedApplication": answer}))
    return {check.field: check.verdict for check in record.checks if check.verdict not in PASSING}


@pytest.mark.parametrize("pack", PACKS, ids=lambda pack: pack.name)
def test_the_right_answers_go_straight_through(pack: Pack) -> None:
    documents, _ = parse_pack(pack, PyMuPDFParser())

    found = flagged(to_extracted(pack.answer_key()), documents)

    planted = {"addressed_to_model": "ADDRESSED_TO_MODEL"}
    assert found == (planted if pack.case == "planted_instruction" else {}), "no false alarm"


@pytest.mark.parametrize("pack", load_packs("tuning")[:4], ids=lambda pack: pack.name)
def test_swapping_any_two_fields_of_a_kind_flags_both(pack: Pack) -> None:
    documents, _ = parse_pack(pack, PyMuPDFParser())
    answer = to_extracted(pack.answer_key())

    for kind in SAME_KIND:
        for one, other in itertools.combinations(kind, 2):
            swapped = {one: getattr(answer, other), other: getattr(answer, one)}
            found = flagged(answer.model_copy(update=swapped), documents)
            blank = {name for name, field in swapped.items() if field.evidence is None}
            assert set(swapped) - blank <= set(found), f"{one} and {other} swapped"
