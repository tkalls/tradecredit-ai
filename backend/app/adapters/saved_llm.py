"""LLMProvider that repeats what a real model said about a pack, for a demo with no model running.

Only packs with a saved answer work, and only with the same files. `tests/evals/save_answers.py`
saves them. Everything after the model runs for real: the checks, the score and the decision.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.domain.documents import ParsedDocument
from app.domain.errors import PermanentError
from app.domain.ports import LLMResult, LLMUsage


def saved_answer(
    documents: Sequence[ParsedDocument], result: LLMResult[BaseModel]
) -> dict[str, Any]:
    """What the file of a pack's saved answer holds."""
    return {
        "documents": _contents(documents),
        "usage": asdict(result.usage),
        "answer": result.value.model_dump(mode="json"),
    }


class SavedLLM:
    def __init__(self, folder: Path) -> None:
        saved = [json.loads(path.read_text("utf-8")) for path in sorted(folder.glob("*.json"))]
        self._saved = {entry["documents"]: entry for entry in saved}

    def extract[T: BaseModel](
        self, documents: Sequence[ParsedDocument], schema: type[T], instructions: str
    ) -> LLMResult[T]:
        entry = self._saved.get(_contents(documents))
        if entry is None:
            raise PermanentError(
                "no saved answer for these documents: only the demo packs have one"
            )
        usage = LLMUsage(**entry["usage"])
        # The record must never pass for a live run.
        return LLMResult(
            value=schema.model_validate(entry["answer"]),
            usage=replace(usage, model=f"saved:{usage.model}"),
        )


def _contents(documents: Sequence[ParsedDocument]) -> str:
    """One id for a pack's names and text, whatever order its files were uploaded in."""
    pages = sorted([document.name, *document.pages] for document in documents)
    return hashlib.sha256(json.dumps(pages).encode()).hexdigest()
