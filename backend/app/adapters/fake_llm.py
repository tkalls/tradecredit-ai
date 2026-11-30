"""A stand-in LLMProvider for tests: canned answers, a fixed usage, and failures on request."""

from collections.abc import Callable, Mapping, Sequence

from pydantic import BaseModel

from app.domain.documents import ParsedDocument
from app.domain.ports import LLMOutputInvalid, LLMResult, LLMUsage

FAKE_USAGE = LLMUsage(
    model="fake",
    effort="none",
    input_tokens=0,
    output_tokens=0,
    cache_read_tokens=0,
    cache_write_tokens=0,
    latency_ms=0.0,
)

type Answer = Callable[[Sequence[ParsedDocument], type[BaseModel], str], BaseModel]


class FakeLLM:
    """Answers from `answers`, keyed by schema class name, or by calling it.

    The first `fail_times` calls raise LLMOutputInvalid, so tests can exercise retries.
    """

    def __init__(self, answers: Mapping[str, BaseModel] | Answer, *, fail_times: int = 0) -> None:
        self._answers = answers
        self._failures_left = fail_times
        self.calls = 0

    def extract[T: BaseModel](
        self, documents: Sequence[ParsedDocument], schema: type[T], instructions: str
    ) -> LLMResult[T]:
        self.calls += 1
        if self._failures_left > 0:
            self._failures_left -= 1
            raise LLMOutputInvalid("FakeLLM was told to fail")

        if callable(self._answers):
            value = self._answers(documents, schema, instructions)
        else:
            value = self._answers[schema.__name__]
        if not isinstance(value, schema):
            raise TypeError(
                f"FakeLLM has a {type(value).__name__}, but {schema.__name__} was asked"
            )
        return LLMResult(value=value, usage=FAKE_USAGE)
