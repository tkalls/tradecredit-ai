"""The four demo packs, from upload to an answer, through the app as main.py wires it.

The model is the one stand-in: it answers with each pack's own key.
"""

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import main
from app.adapters.fake_llm import FakeLLM
from app.domain.application import ApplicationState as S
from app.services.extract import extract_step
from tests.evals.answer_key import to_extracted

DEMO = Path(__file__).parents[3] / "data" / "synthetic" / "v3" / "packs" / "demo"
WORKING = {S.RECEIVED, S.PARSING, S.EXTRACTING, S.SCORING, S.DECIDING}


def submit(client: TestClient, pack: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Upload the pack and wait until the worker has nothing left to do on it."""
    key = json.loads((DEMO / pack / "expected.json").read_text(encoding="utf-8"))["fields"]
    llm = FakeLLM({"ExtractedApplication": to_extracted(key)})
    step = extract_step(main.parsed, llm, main.extractions)
    monkeypatch.setitem(main.steps, S.EXTRACTING, step)
    files = [("files", (p.name, p.read_bytes())) for p in sorted((DEMO / pack).glob("*.pdf"))]
    id = client.post("/applications", files=files).json()["application_id"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        body: dict[str, Any] = client.get(f"/applications/{id}").json()
        if body["state"] not in WORKING:
            return body
        time.sleep(0.05)
    raise AssertionError(f"{pack} is still in {body['state']}")


@pytest.mark.parametrize(
    ("pack", "state", "outcome", "clause"),
    [
        ("fund", S.DECIDED, "FUND", "4.1"),
        ("refer", S.NEEDS_REVIEW_DECISION, "REFER", "2.3"),
        ("decline", S.DECIDED, "DECLINE", "4.3"),
    ],
)
def test_a_pack_gets_its_answer_with_reasons_that_open_on_the_page(
    pack: str, state: S, outcome: str, clause: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(main.app) as client:
        body = submit(client, pack, monkeypatch)

    decision = body["decision"]
    assert (body["state"], decision["proposed"]) == (state, outcome)
    assert decision["reasons"][0]["clause"] == clause, "what settled it comes first"
    fields = {field["name"]: field for field in body["fields"]}
    cited = {name for reason in decision["reasons"] for name in reason["fields"]}
    assert cited and all(fields[name]["place"]["boxes"] for name in cited)


def test_a_note_to_the_model_stops_for_a_person_before_any_score(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(main.app) as client:
        body = submit(client, "planted-note", monkeypatch)

    assert body["state"] == S.NEEDS_REVIEW_EXTRACTION
    assert body["score"] is None and body["alerts"][0]["place"]["boxes"]
