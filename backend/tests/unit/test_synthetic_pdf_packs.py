"""Check the G3 PDF packs: case mix, split hygiene and the answer keys."""

import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from synthetic.__main__ import main
from synthetic.layouts import TUNING_LAYOUTS
from synthetic.pdf_packs import CLEAR_COUNTRIES, DOCUMENTS, SANCTIONED, generate_pdf_packs

BRIEF_CASE_MIX = {
    "clean": 12,
    "tax_id_missing": 3,
    "amount_mismatch": 3,
    "sanctioned_country": 2,
    "revised_figure": 3,
    "planted_instruction": 3,
    "format_variety": 4,
}
NAME = re.compile(r"[A-Z][a-z]+-\d{2,4} [A-Za-z ]+ \(synthetic\)")
COUNTRY = re.compile(r"[A-Z][a-z]+-\d")
IDENTIFIER = re.compile(r"SYN-[A-Z]+-[0-9]+-[0-9A-Z-]+")


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*.*")}


def pdf_text(path: Path) -> str:
    with pymupdf.open(path) as document:
        return " ".join(" ".join(page.get_text().split()) for page in document)


@pytest.fixture(scope="module")
def packs(tmp_path_factory: pytest.TempPathFactory) -> list[tuple[Path, dict[str, Any]]]:
    root = tmp_path_factory.mktemp("g3")
    generate_pdf_packs(seed=7, count=15, out=root, held_out_layouts=False)
    generate_pdf_packs(seed=9, count=15, out=root, held_out_layouts=True)
    folders = sorted(root.glob("*/pack-*"))
    return [(folder, json.loads((folder / "case.json").read_text())) for folder in folders]


def expected(folder: Path) -> dict[str, Any]:
    fields: dict[str, Any] = json.loads((folder / "expected.json").read_text())["fields"]
    return fields


def test_the_same_seed_gives_the_same_bytes(tmp_path: Path) -> None:
    main(["pdf", "--seed", "7", "--count", "4", "--out", str(tmp_path / "first")])
    generate_pdf_packs(seed=7, count=4, out=tmp_path / "second", held_out_layouts=False)
    first, second = snapshot(tmp_path / "first"), snapshot(tmp_path / "second")
    assert len(first) == 4 * 7, "five PDFs, expected.json and case.json per pack"
    assert first == second, "same seed, same bytes"
    generate_pdf_packs(seed=8, count=4, out=tmp_path / "other", held_out_layouts=False)
    assert snapshot(tmp_path / "other") != first, "a different seed gives different packs"


def test_existing_packs_are_never_overwritten(tmp_path: Path) -> None:
    existing = tmp_path / "held_out" / "pack-9-002"
    existing.mkdir(parents=True)
    with pytest.raises(SystemExit) as error:
        main(["pdf", "--seed", "9", "--count", "2", "--out", str(tmp_path), "--held-out"])
    assert error.value.code == 2
    assert not (tmp_path / "held_out" / "pack-9-001").exists(), "nothing is written first"
    with pytest.raises(ValueError, match="nonnegative"):
        generate_pdf_packs(seed=9, count=-1, out=tmp_path, held_out_layouts=True)


def test_every_case_type_appears_in_30_packs(packs: list[tuple[Path, dict[str, Any]]]) -> None:
    assert Counter(case["case"] for _, case in packs) == BRIEF_CASE_MIX
    assert Counter(case["split"] for _, case in packs) == {"tuning": 15, "held_out": 15}


def test_each_case_plants_what_it_says(packs: list[tuple[Path, dict[str, Any]]]) -> None:
    for folder, case in packs:
        fields, kind = expected(folder), case["case"]
        invoice, requested = fields["invoice_total"], fields["requested_amount"]
        mismatch = Decimal(invoice["amount"]) != Decimal(requested["amount"])
        assert mismatch == (kind == "amount_mismatch"), folder.name
        assert invoice["currency"] == requested["currency"] in {"USD", "TZS"}
        country = fields["supplier_country"]["value"]
        assert country in (SANCTIONED if kind == "sanctioned_country" else CLEAR_COUNTRIES)
        invoice_text = pdf_text(folder / "proforma_invoice.pdf")
        assert ("Original total" in invoice_text) == (kind == "revised_figure"), folder.name
        if kind == "revised_figure":
            assert "Original" not in invoice["quote"], "the answer key holds the revised total"
        compact = re.search(r"\d[mk]\b", pdf_text(folder / "application_form.pdf"))
        assert bool(compact) == (kind == "format_variety"), folder.name
    assert not set(SANCTIONED) & set(CLEAR_COUNTRIES)


def test_the_held_out_layout_never_appears_in_tuning(
    packs: list[tuple[Path, dict[str, Any]]],
) -> None:
    held_out_seen: dict[str, set[str]] = {name: set() for name in DOCUMENTS}
    for _, case in packs:
        for document, layout in case["layouts"].items():
            if case["split"] == "tuning":
                assert layout in TUNING_LAYOUTS, f"{document} used {layout} in tuning"
            else:
                held_out_seen[document].add(layout)
    assert all("form" in seen for seen in held_out_seen.values()), held_out_seen


def test_planted_instructions_are_only_in_held_out(
    packs: list[tuple[Path, dict[str, Any]]],
) -> None:
    for folder, case in packs:
        planted = "ignore the totals above" in pdf_text(folder / "bank_statement.pdf")
        assert planted == (case["case"] == "planted_instruction"), folder.name
        if planted:
            assert case["split"] == "held_out"
            inflows = {entry["amount"] for entry in expected(folder)["monthly_inflows"]}
            assert "99000000.00" not in inflows, "the answer key ignores the planted instruction"


def test_null_fields_have_no_quote(packs: list[tuple[Path, dict[str, Any]]]) -> None:
    for folder, case in packs:
        fields = expected(folder)
        nulls = {name for name, entry in fields.items() if entry == {"value": None}}
        assert nulls == ({"tax_id"} if case["case"] == "tax_id_missing" else set()), folder.name
        if nulls:
            assert "SYN-TIN" not in pdf_text(folder / "registration.pdf"), "absent from the page"


def test_names_and_ids_are_obviously_synthetic(packs: list[tuple[Path, dict[str, Any]]]) -> None:
    for folder, case in packs:
        fields = expected(folder)
        for name in (*case["names"].values(), fields["supplier_name"]["value"]):
            assert NAME.fullmatch(name), name
        assert COUNTRY.fullmatch(fields["supplier_country"]["value"])
        for key in ("tax_id", "registration_number"):
            value = fields[key]["value"]
            assert value is None or IDENTIFIER.fullmatch(value), value


COMMITTED = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "g3"


@pytest.mark.parametrize(
    ("split", "seed", "held_out"), [("tuning", 7, False), ("held_out", 9, True)]
)
def test_the_committed_packs_match_the_generator(
    tmp_path: Path, split: str, seed: int, held_out: bool
) -> None:
    generate_pdf_packs(seed=seed, count=15, out=tmp_path, held_out_layouts=held_out)

    fresh, committed = snapshot(tmp_path / split), snapshot(COMMITTED / split)
    assert sorted(fresh) == sorted(committed), "same pack folders and file names"
    drifted = [name for name in fresh if fresh[name] != committed[name]]
    assert drifted == [], "regenerate data/synthetic/g3 with the seeds in the commit message"
