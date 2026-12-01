"""LLMProvider backed by a local OpenAI-compatible server (Ollama on dojo, llama-server on the M4).

Standard library only. Manual check against a running server (never run in CI), from backend/:
    TC_LOCAL_URL=http://127.0.0.1:8080/v1 TC_LOCAL_MODEL=qwen3-8b \
        uv run python -m app.adapters.local_llm --smoke
"""

import argparse
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ValidationError

from app.adapters.anthropic_llm import render_documents
from app.config import Settings
from app.domain.documents import ParsedDocument
from app.domain.errors import PermanentError
from app.domain.ports import LLMOutputInvalid, LLMResult, LLMUsage

logger = logging.getLogger(__name__)


def usage_recipe(model: str, sampling: Mapping[str, float]) -> tuple[str, str]:
    """The model and effort a LocalLLM puts in its usage, so the eval can fingerprint up front."""
    # Sampling goes in the effort slot so the eval fingerprint changes when it does.
    effort = "".join(["none", *(f",{k}={v}" for k, v in sorted(sampling.items()))])
    return f"local:{model}", effort


class LocalLLM:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        timeout_s: float = 600,
        sampling: Mapping[str, float] | None = None,
    ) -> None:
        if urllib.parse.urlsplit(base_url).scheme not in ("http", "https"):
            raise ValueError(f"base_url must be http(s), not {base_url!r}")
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._timeout_s = timeout_s
        self._sampling = dict(sampling or {})

    def extract[T: BaseModel](
        self, documents: Sequence[ParsedDocument], schema: type[T], instructions: str
    ) -> LLMResult[T]:
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": render_documents(documents)},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            },
            # Ollama reads reasoning_effort; llama-server only honours the chat-template switch.
            "reasoning_effort": "none",
            "chat_template_kwargs": {"enable_thinking": False},
            **self._sampling,
        }
        started = time.perf_counter()
        reply = self._post(body)
        latency_ms = (time.perf_counter() - started) * 1000

        try:
            content = reply["choices"][0]["message"]["content"]
            value = schema.model_validate_json(content)
        except (KeyError, IndexError, TypeError) as error:
            raise LLMOutputInvalid("the reply has no choices[0].message.content") from error
        except ValidationError as error:
            raise LLMOutputInvalid(f"the answer didn't fit {schema.__name__}") from error

        usage_in = reply.get("usage") or {}
        model, effort = usage_recipe(self._model, self._sampling)
        usage = LLMUsage(
            model=model,
            effort=effort,
            input_tokens=usage_in.get("prompt_tokens", 0),
            output_tokens=usage_in.get("completion_tokens", 0),
            cache_read_tokens=0,
            cache_write_tokens=0,
            latency_ms=latency_ms,
        )
        logger.info("llm extract url=%s usage=%s", self._url, usage)
        return LLMResult(value=value, usage=usage)

    def _post(self, body: Mapping[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310 - scheme checked in __init__
            self._url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:  # noqa: S310
                reply: dict[str, Any] = json.load(response)
                return reply
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:500]
            if 400 <= error.code < 500:
                raise PermanentError(f"HTTP {error.code} from {self._url}: {detail}") from error
            raise ConnectionError(f"HTTP {error.code} from {self._url}: {detail}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise ConnectionError(f"no answer from {self._url}: {error}") from error
        except json.JSONDecodeError as error:
            raise LLMOutputInvalid(f"the server at {self._url} didn't send JSON") from error


class _SmokeAnswer(BaseModel):
    importer_name: str
    invoice_total: float


def _smoke() -> None:  # pragma: no cover - manual check against a running server
    settings = Settings.from_env()
    llm = LocalLLM(settings.local_url, settings.local_model, sampling=settings.local_sampling)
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
