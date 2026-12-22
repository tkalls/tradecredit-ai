"""Wires the real pieces together. Run it with: uv run uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

import anthropic
from fastapi import FastAPI

from app.adapters.anthropic_llm import AnthropicLLM
from app.adapters.fake_llm import FakeLLM
from app.adapters.local_llm import LocalLLM
from app.adapters.policy_file import load_policy
from app.adapters.pymupdf_pages import PyMuPDFPages
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.adapters.saved_llm import SavedLLM
from app.adapters.stores import open_stores
from app.api.applications import create_app
from app.api.dependencies import Dependencies
from app.config import Settings
from app.domain.application import ApplicationState
from app.domain.ports import LLMProvider
from app.services.decide import decide_step
from app.services.extract import extract_step
from app.services.pipeline import RetryPolicy, parse_step
from app.services.score import score_step
from app.workers.loop import Worker

_DATASET = Path(__file__).parents[2] / "data" / "synthetic" / "v3"
DEMO_PACKS, MODEL_ANSWERS = _DATASET / "packs" / "demo", _DATASET / "model_answers"


def build_llm(settings: Settings) -> LLMProvider:
    """The LLMProvider that TC_LLM_PROVIDER names: anthropic, local, saved or fake."""
    match settings.llm_provider:
        case "anthropic":
            client = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2)
            return AnthropicLLM(client, settings.model, settings.effort)
        case "local":
            return LocalLLM(
                settings.local_url, settings.local_model, sampling=settings.local_sampling
            )
        case "saved":
            return SavedLLM(MODEL_ANSWERS)
        case "fake":
            return FakeLLM({})
        case other:
            raise ValueError(
                f"TC_LLM_PROVIDER must be anthropic, local, saved or fake, not {other!r}"
            )


settings = Settings.from_env()
stores = open_stores(settings)
uow, queue, storage = stores.uow, stores.queue, stores.storage
parsed, extractions = stores.parsed, stores.extractions
scores, decisions = stores.scores, stores.decisions
policy, reference = load_policy()
llm = build_llm(settings)
steps = {
    ApplicationState.PARSING: parse_step(storage, PyMuPDFParser(), parsed),
    ApplicationState.EXTRACTING: extract_step(parsed, llm, extractions),
    ApplicationState.SCORING: score_step(extractions, uow, reference, scores, date.today),
    ApplicationState.DECIDING: decide_step(scores, decisions, policy),
}


@asynccontextmanager
async def lifespan(api: FastAPI) -> AsyncIterator[None]:
    # shortcut: the worker is a thread inside the API process, which the in-memory stores need;
    # give it its own process once every deployment uses Postgres.
    worker = Worker(queue, uow, steps, RetryPolicy())
    worker.start()
    yield
    worker.stop()
    worker.join(timeout=5)


app = create_app(
    Dependencies(
        uow=uow,
        queue=queue,
        storage=storage,
        parsed=parsed,
        extractions=extractions,
        scores=scores,
        decisions=decisions,
        pages=PyMuPDFPages(),
        policy=policy,
    ),
    lifespan,
)
