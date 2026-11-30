"""Wires the real pieces together. Run it with: uv run uvicorn app.main:app --reload"""

import anthropic

from app.adapters.anthropic_llm import AnthropicLLM
from app.adapters.fake_llm import FakeLLM
from app.adapters.local_llm import LocalLLM
from app.adapters.memory import InMemoryJobQueue, InMemoryUnitOfWork
from app.api.applications import create_app
from app.config import Settings
from app.domain.ports import LLMProvider

app = create_app(InMemoryUnitOfWork(), InMemoryJobQueue())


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
