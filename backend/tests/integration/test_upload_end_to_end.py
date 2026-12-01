"""A synthetic PDF pack goes in over HTTP and the wired worker parses it to EXTRACTING.

The extract step is taken off the menu here; test_extract_stage covers it with FakeLLM.
"""

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.domain.application import ApplicationState
from synthetic.pdf_packs import generate_pdf_packs


def test_an_uploaded_pack_is_parsed_and_reaches_extracting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(main.steps, ApplicationState.EXTRACTING)
    generate_pdf_packs(seed=3, count=1, out=tmp_path, held_out_layouts=False)
    pdfs = sorted((tmp_path / "tuning" / "pack-3-001").glob("*.pdf"))
    files = [("files", (path.name, path.read_bytes(), "application/pdf")) for path in pdfs]

    with TestClient(main.app) as client:
        posted = client.post("/applications", files=files)
        assert posted.status_code == 202, "the upload is accepted"
        url = f"/applications/{posted.json()['application_id']}"
        deadline = time.monotonic() + 10
        while (body := client.get(url).json())["state"] in {"RECEIVED", "PARSING"}:
            assert time.monotonic() < deadline, f"still {body['state']} after 10 s"
            time.sleep(0.05)

    assert body["state"] == "EXTRACTING", "parsed, and stopped where the menu ends"
    assert [(e["from"], e["to"]) for e in body["history"]] == [
        ("RECEIVED", "PARSING"),
        ("PARSING", "EXTRACTING"),
    ], "the history shows both moves"
    assert len(main.parsed.get(body["id"])) == len(pdfs), "the parse step read every uploaded file"
