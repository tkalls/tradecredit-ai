"""The reference test: every quote in every answer key is really on its stated page."""

import json
from pathlib import Path

import pymupdf

from synthetic.pdf_packs import generate_pdf_packs


def page_texts(path: Path) -> list[str]:
    # shortcut: calls pymupdf directly; switch to brief 01's PyMuPDFParser once it merges.
    with pymupdf.open(path) as document:
        return [page.get_text() for page in document]


def collapse(text: str) -> str:
    # shortcut: whitespace-collapsed containment; switch to brief 06's find_quote once it lands.
    return " ".join(text.split())


def test_every_reference_quote_is_in_the_parsed_text(tmp_path: Path) -> None:
    generate_pdf_packs(seed=7, count=15, out=tmp_path, held_out_layouts=False)
    generate_pdf_packs(seed=9, count=15, out=tmp_path, held_out_layouts=True)
    packs = sorted(tmp_path.glob("*/pack-*"))
    assert len(packs) == 30
    checked = 0
    for pack in packs:
        fields = json.loads((pack / "expected.json").read_text())["fields"]
        pages = {name: page_texts(pack / name) for name in {p.name for p in pack.glob("*.pdf")}}
        for name, value in fields.items():
            for entry in value if isinstance(value, list) else [value]:
                if entry.get("value", entry.get("amount")) is None:
                    continue
                text = pages[entry["document"]][entry["page"] - 1]
                assert collapse(entry["quote"]) in collapse(text), f"{pack.name} {name}"
                checked += 1
    assert checked >= 30 * 20, "every pack has at least 20 non-null quotes"
