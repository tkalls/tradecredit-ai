"""AnthropicLLM against a stub client: no network, no key."""

from types import SimpleNamespace
from typing import Any, cast

import anthropic
import httpx2
import pytest
from pydantic import BaseModel, ValidationError

from app.adapters.anthropic_llm import AnthropicLLM
from app.domain.documents import ParsedDocument
from app.domain.errors import PermanentError
from app.domain.ports import LLMOutputInvalid

INSTRUCTIONS = "Fill in the schema from the documents."


class Answer(BaseModel):
    importer_name: str


class StubMessages:
    def __init__(self, response: object = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.kwargs: dict[str, Any] = {}

    def parse(self, **kwargs: Any) -> object:
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.response


def canned_response(
    stop_reason: str = "end_turn",
    parsed_output: BaseModel | None = None,
    cache_read: int | None = 900,
    cache_write: int | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop_reason,
        parsed_output=parsed_output or Answer(importer_name="Example Traders Ltd"),
        usage=SimpleNamespace(
            input_tokens=120,
            output_tokens=30,
            cache_read_input_tokens=cache_read,
            cache_creation_input_tokens=cache_write,
        ),
        _request_id="req_stub",
    )


def make_llm(stub: StubMessages, effort: str = "medium") -> AnthropicLLM:
    client = cast(anthropic.Anthropic, SimpleNamespace(messages=stub))
    return AnthropicLLM(client, model="claude-opus-5-5", effort=effort)


DOCUMENTS = [
    ParsedDocument(name="invoice.pdf", pages=("page one text", "page two text"), parser="stub"),
    ParsedDocument(name="bill_of_lading.pdf", pages=("lading text",), parser="stub"),
]


def test_the_instructions_are_cached_and_the_documents_are_not() -> None:
    stub = StubMessages(canned_response())

    make_llm(stub).extract(DOCUMENTS, Answer, INSTRUCTIONS)

    assert stub.kwargs["system"] == [
        {"type": "text", "text": INSTRUCTIONS, "cache_control": {"type": "ephemeral"}}
    ], "the fixed instructions are one cached system block"
    (message,) = stub.kwargs["messages"]
    assert message["role"] == "user"
    assert isinstance(message["content"], str), "the documents are plain text with no cache marker"
    assert INSTRUCTIONS not in message["content"], "nothing per-pack sits in the cached prefix"


def test_every_page_is_labelled_with_its_document_and_number() -> None:
    stub = StubMessages(canned_response())

    make_llm(stub).extract(DOCUMENTS, Answer, INSTRUCTIONS)

    content = stub.kwargs["messages"][0]["content"]
    assert content == (
        "=== invoice.pdf, page 1 ===\npage one text\n\n"
        "=== invoice.pdf, page 2 ===\npage two text\n\n"
        "=== bill_of_lading.pdf, page 1 ===\nlading text"
    ), "pages are numbered from 1 within each document"


def test_no_temperature_is_sent_and_effort_is() -> None:
    stub = StubMessages(canned_response())

    make_llm(stub, effort="high").extract(DOCUMENTS, Answer, INSTRUCTIONS)

    assert "temperature" not in stub.kwargs, "current models reject temperature with a 400"
    assert "tool_choice" not in stub.kwargs, "forced tool_choice is a 400 too"
    assert stub.kwargs["output_config"] == {"effort": "high"}
    assert stub.kwargs["output_format"] is Answer, "structured outputs validate against the schema"
    assert stub.kwargs["model"] == "claude-opus-5-5"


def test_an_unknown_effort_is_rejected_up_front() -> None:
    with pytest.raises(ValueError, match="effort"):
        make_llm(StubMessages(), effort="extreme")


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_a_refusal_is_reported_as_invalid_output(stop_reason: str) -> None:
    stub = StubMessages(canned_response(stop_reason=stop_reason))

    with pytest.raises(LLMOutputInvalid, match=stop_reason):
        make_llm(stub).extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_an_answer_that_does_not_fit_the_schema_is_invalid_output() -> None:
    with pytest.raises(ValidationError) as caught:
        Answer.model_validate({})
    stub = StubMessages(error=caught.value)

    with pytest.raises(LLMOutputInvalid, match="Answer"):
        make_llm(stub).extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_a_missing_parsed_output_is_invalid_output() -> None:
    response = canned_response()
    response.parsed_output = None
    stub = StubMessages(response)

    with pytest.raises(LLMOutputInvalid):
        make_llm(stub).extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_usage_includes_cache_tokens_and_latency() -> None:
    stub = StubMessages(canned_response(cache_read=900, cache_write=None))

    result = make_llm(stub).extract(DOCUMENTS, Answer, INSTRUCTIONS)

    assert result.value == Answer(importer_name="Example Traders Ltd")
    usage = result.usage
    assert (usage.input_tokens, usage.output_tokens) == (120, 30)
    assert usage.cache_read_tokens == 900
    assert usage.cache_write_tokens == 0, "a None from the API counts as 0"
    assert usage.latency_ms >= 0
    assert (usage.model, usage.effort) == ("claude-opus-5-5", "medium"), "the eval fingerprint"


@pytest.mark.parametrize(
    ("error_class", "status"),
    [
        (anthropic.AuthenticationError, 401),
        (anthropic.PermissionDeniedError, 403),
        (anthropic.NotFoundError, 404),
        (anthropic.BadRequestError, 400),
    ],
)
def test_a_bad_key_is_permanent_not_retried(
    error_class: type[anthropic.APIStatusError], status: int
) -> None:
    response = httpx2.Response(
        status,
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
        headers={"request-id": "req_stub"},
    )
    stub = StubMessages(error=error_class("nope", response=response, body=None))

    with pytest.raises(PermanentError, match="req_stub"):
        make_llm(stub).extract(DOCUMENTS, Answer, INSTRUCTIONS)
