"""LLMProvider backed by Claude, through the Anthropic SDK's structured outputs.

Manual check (needs a real key, never run in CI), from backend/:
    uv run --env-file .env python -m app.adapters.anthropic_llm --smoke
"""

import argparse
import logging
import time
from collections.abc import Sequence
from typing import Literal, cast, get_args

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.domain.documents import ParsedDocument
from app.domain.errors import PermanentError
from app.domain.ports import LLMOutputInvalid, LLMResult, LLMUsage

logger = logging.getLogger(__name__)

Effort = Literal["low", "medium", "high", "xhigh", "max"]

# Our bugs or config, not flakiness: retrying only burns money. The SDK retries 429/5xx itself.
_PERMANENT_ERRORS = (
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
    anthropic.BadRequestError,
)


def render_documents(documents: Sequence[ParsedDocument]) -> str:
    """Every page under a `=== <name>, page <n> ===` label, so a quote traces to its page."""
    return "\n\n".join(
        f"=== {document.name}, page {number} ===\n{text}"
        for document in documents
        for number, text in enumerate(document.pages, start=1)
    )


class AnthropicLLM:
    def __init__(
        self, client: anthropic.Anthropic, model: str, effort: str, max_tokens: int = 16000
    ) -> None:
        if effort not in get_args(Effort):
            raise ValueError(f"effort must be one of {get_args(Effort)}, not {effort!r}")
        self._client = client
        self._model = model
        self._effort = cast(Effort, effort)
        self._max_tokens = max_tokens

    def extract[T: BaseModel](
        self, documents: Sequence[ParsedDocument], schema: type[T], instructions: str
    ) -> LLMResult[T]:
        started = time.perf_counter()
        try:
            response = self._client.messages.parse(
                model=self._model,
                max_tokens=self._max_tokens,
                system=[
                    {"type": "text", "text": instructions, "cache_control": {"type": "ephemeral"}}
                ],
                messages=[{"role": "user", "content": render_documents(documents)}],
                output_config={"effort": self._effort},
                output_format=schema,
            )
        except _PERMANENT_ERRORS as error:
            raise PermanentError(
                f"{type(error).__name__} ({error.status_code}), request {error.request_id}"
            ) from error
        except ValidationError as error:
            raise LLMOutputInvalid(f"the answer didn't fit {schema.__name__}") from error
        latency_ms = (time.perf_counter() - started) * 1000

        if response.stop_reason in ("refusal", "max_tokens"):
            raise LLMOutputInvalid(f"stop_reason was {response.stop_reason}")
        value = response.parsed_output
        if value is None:
            raise LLMOutputInvalid(f"no {schema.__name__} in the answer")

        usage = LLMUsage(
            model=self._model,
            effort=self._effort,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cache_read_tokens=response.usage.cache_read_input_tokens or 0,
            cache_write_tokens=response.usage.cache_creation_input_tokens or 0,
            latency_ms=latency_ms,
        )
        logger.info("llm extract request=%s usage=%s", response._request_id, usage)
        return LLMResult(value=value, usage=usage)


class _SmokeAnswer(BaseModel):
    importer_name: str
    invoice_total: float


def _smoke() -> None:  # pragma: no cover - manual check with a real key
    settings = Settings.from_env()
    if not settings.anthropic_api_key:
        raise SystemExit(
            "ANTHROPIC_API_KEY is empty: put it in backend/.env and use --env-file .env"
        )
    llm = AnthropicLLM(anthropic.Anthropic(max_retries=2), settings.model, settings.effort)
    document = ParsedDocument(
        name="invoice.pdf",
        pages=(
            "Commercial invoice\nImporter: Example Traders Ltd (synthetic)\nTotal: USD 12,500.00",
        ),
        parser="smoke",
    )
    result = llm.extract([document], _SmokeAnswer, "Fill in the fields from the documents.")
    print(result.value)
    print(result.usage)


if __name__ == "__main__":  # pragma: no cover
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="send one tiny synthetic document")
    if parser.parse_args().smoke:
        _smoke()
    else:
        parser.print_help()
