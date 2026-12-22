"""Wires the real pieces together. Run it with: uv run uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anthropic
from fastapi import FastAPI

from app.adapters.anthropic_llm import AnthropicLLM
from app.adapters.fake_llm import FakeLLM
from app.adapters.local_llm import LocalLLM
from app.adapters.memory import (
    InMemoryDecisionStore,
    InMemoryExtractionStore,
    InMemoryFileStorage,
    InMemoryJobQueue,
    InMemoryParsedStore,
    InMemoryScoreStore,
    InMemoryUnitOfWork,
)
from app.adapters.pymupdf_pages import PyMuPDFPages
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.api.applications import create_app
from app.api.dependencies import Dependencies
from app.config import Settings
from app.domain.application import ApplicationState
from app.domain.policy import Policy
from app.domain.ports import LLMProvider
from app.services.decide import decide_step
from app.services.extract import extract_step
from app.services.pipeline import RetryPolicy, parse_step
from app.workers.loop import Worker


def build_llm(settings: Settings) -> LLMProvider:
    """The LLMProvider that TC_LLM_PROVIDER names: anthropic, local or fake."""
    match settings.llm_provider:
        case "anthropic":
            client = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2)
            return AnthropicLLM(client, settings.model, settings.effort)
        case "local":
            return LocalLLM(
                settings.local_url, settings.local_model, sampling=settings.local_sampling
            )
        case "fake":
            return FakeLLM({})
        case other:
            raise ValueError(f"TC_LLM_PROVIDER must be anthropic, local or fake, not {other!r}")


uow = InMemoryUnitOfWork()
queue = InMemoryJobQueue()
storage = InMemoryFileStorage()
parsed = InMemoryParsedStore()
extractions = InMemoryExtractionStore()
scores = InMemoryScoreStore()
decisions = InMemoryDecisionStore()
policy: Policy = {}
llm = build_llm(Settings.from_env())
steps = {
    ApplicationState.PARSING: parse_step(storage, PyMuPDFParser(), parsed),
    ApplicationState.EXTRACTING: extract_step(parsed, llm, extractions),
    # SCORING has no step yet, so an application stops there until the scorecard is wired in.
    ApplicationState.DECIDING: decide_step(scores, decisions, policy),
}


@asynccontextmanager
async def lifespan(api: FastAPI) -> AsyncIterator[None]:
    # shortcut: the worker is a thread inside the API process because every store lives in this
    # process's memory; give it its own process (Celery) once the stores move to Postgres and Redis.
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
