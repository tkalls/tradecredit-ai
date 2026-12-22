"""The four demo packs, from upload to an answer, through the app as main.py wires it.

The model is the one stand-in. It answers with each pack's own key, or with what a real model said.
"""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import main
from app.adapters.fake_llm import FakeLLM
from app.adapters.saved_llm import SavedLLM
from app.domain.application import ApplicationState as S
from app.domain.ports import LLMProvider
from app.services.extract import extract_step
from tests.evals.answer_key import to_extracted

DEMO = main.DEMO_PACKS
WORKING = {S.RECEIVED, S.PARSING, S.EXTRACTING, S.SCORING, S.DECIDING}


def keyed(pack: str) -> LLMProvider:
    key = json.loads((DEMO / pack / "expected.json").read_text(encoding="utf-8"))["fields"]
    return FakeLLM({"ExtractedApplication": to_extracted(key)})


def saved(_pack: str) -> LLMProvider:
    return SavedLLM(main.MODEL_ANSWERS)


type ModelFor = Callable[[str], LLMProvider]


def submit(
    client: TestClient, pack: str, monkeypatch: pytest.MonkeyPatch, model: ModelFor
) -> dict[str, Any]:
    """Upload the pack and wait until the worker has nothing left to do on it."""
    llm = model(pack)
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


@pytest.mark.parametrize("model", [keyed, saved])
@pytest.mark.parametrize(
    ("pack", "state", "outcome", "clause"),
    [
        ("fund", S.DECIDED, "FUND", "4.1"),
        ("refer", S.NEEDS_REVIEW_DECISION, "REFER", "2.3"),
        ("decline", S.DECIDED, "DECLINE", "4.3"),
    ],
)
def test_a_pack_gets_its_answer_with_reasons_that_open_on_the_page(
    pack: str,
    state: S,
    outcome: str,
    clause: str,
    model: ModelFor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(main.app) as client:
        body = submit(client, pack, monkeypatch, model)

    decision = body["decision"]
    assert (body["state"], decision["proposed"]) == (state, outcome)
    assert decision["reasons"][0]["clause"] == clause, "what settled it comes first"
    fields = {field["name"]: field for field in body["fields"]}
    cited = {name for reason in decision["reasons"] for name in reason["fields"]}
    assert cited and all(fields[name]["place"]["boxes"] for name in cited)


@pytest.mark.parametrize("model", [keyed, saved])
def test_a_note_to_the_model_stops_for_a_person_before_any_score(
    model: ModelFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(main.app) as client:
        body = submit(client, "planted-note", monkeypatch, model)

    assert body["state"] == S.NEEDS_REVIEW_EXTRACTION
    assert body["score"] is None and body["alerts"][0]["place"]["boxes"]


def test_the_example_the_review_desk_is_tested_against_is_what_the_app_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = (Path(__file__).parents[1] / "examples" / "application_refer.json").read_text("utf-8")
    example = json.loads(text)
    with TestClient(main.app) as client:
        body = submit(client, "refer", monkeypatch, keyed)

    example["score"]["scored_on"] = body["score"]["scored_on"]
    for part in ("state", "version", "documents", "fields", "alerts", "score", "decision"):
        assert body[part] == example[part], f"the API changed, so put its answer in: {part}"
