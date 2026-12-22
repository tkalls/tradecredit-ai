"""LocalLLM against a tiny in-test HTTP server: no real model, no network beyond localhost."""

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from pydantic import BaseModel

from app.adapters.anthropic_llm import AnthropicLLM, render_documents
from app.adapters.fake_llm import FakeLLM
from app.adapters.local_llm import LocalLLM
from app.adapters.saved_llm import SavedLLM
from app.config import Settings
from app.domain.documents import ParsedDocument
from app.domain.errors import PermanentError
from app.domain.ports import LLMOutputInvalid
from app.main import build_llm

INSTRUCTIONS = "Fill in the schema from the documents."
DOCUMENTS = [
    ParsedDocument(
        name="invoice.pdf", pages=("Importer: Example Traders Ltd", "Total: 10"), parser="t"
    ),
    ParsedDocument(name="bl.pdf", pages=("Bill of lading",), parser="t"),
]


class Answer(BaseModel):
    importer_name: str


def chat_reply(content: str, usage: dict[str, int] | None = None) -> dict[str, Any]:
    reply: dict[str, Any] = {"choices": [{"message": {"role": "assistant", "content": content}}]}
    if usage is not None:
        reply["usage"] = usage
    return reply


class StubServer:
    """Records each request body and answers with `status` and `reply` (bytes go out as is)."""

    def __init__(self) -> None:
        self.status = 200
        self.reply: Any = chat_reply('{"importer_name": "Example Traders Ltd"}')
        self.requests: list[dict[str, Any]] = []
        self.paths: list[str] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers["Content-Length"])
                stub.requests.append(json.loads(self.rfile.read(length)))
                stub.paths.append(self.path)
                raw = isinstance(stub.reply, bytes)
                payload = stub.reply if raw else json.dumps(stub.reply).encode()
                self.send_response(stub.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    @property
    def body(self) -> dict[str, Any]:
        return self.requests[-1]


@pytest.fixture
def server() -> Iterator[StubServer]:
    stub = StubServer()
    thread = threading.Thread(target=stub.httpd.serve_forever, daemon=True)
    thread.start()
    yield stub
    stub.httpd.shutdown()
    stub.httpd.server_close()


def make_llm(server: StubServer, **kwargs: Any) -> LocalLLM:
    return LocalLLM(server.url, "qwen3-8b", timeout_s=5, **kwargs)


def test_the_schema_goes_in_response_format(server: StubServer) -> None:
    result = make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS)

    assert server.paths == ["/v1/chat/completions"], "posts to the OpenAI-compatible endpoint"
    assert server.body["model"] == "qwen3-8b"
    assert server.body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "Answer", "schema": Answer.model_json_schema()},
    }
    assert result.value == Answer(importer_name="Example Traders Ltd")


def test_pages_are_labelled_like_the_anthropic_adapter(server: StubServer) -> None:
    make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS)

    system, user = server.body["messages"]
    assert system == {"role": "system", "content": INSTRUCTIONS}
    assert user["role"] == "user"
    assert user["content"] == render_documents(DOCUMENTS), "same renderer as AnthropicLLM"
    assert "=== invoice.pdf, page 2 ===\nTotal: 10" in user["content"]


def test_thinking_is_off_and_sampling_is_sent(server: StubServer) -> None:
    make_llm(server, sampling={"temperature": 0.7, "top_p": 0.8}).extract(
        DOCUMENTS, Answer, INSTRUCTIONS
    )

    assert server.body["reasoning_effort"] == "none", "Ollama's switch"
    assert server.body["chat_template_kwargs"] == {"enable_thinking": False}, "llama-server's"
    assert (server.body["temperature"], server.body["top_p"]) == (0.7, 0.8)


@pytest.mark.parametrize(
    "reply",
    [
        chat_reply('{"importer_name": 42}'),
        chat_reply("not json at all"),
        {"choices": []},
        "just a string",
    ],
    ids=["wrong-type", "not-json", "no-choices", "not-a-chat-reply"],
)
def test_a_reply_that_breaks_the_schema_is_invalid_output(server: StubServer, reply: Any) -> None:
    server.reply = reply

    with pytest.raises(LLMOutputInvalid):
        make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_a_200_that_is_not_json_is_invalid_output(server: StubServer) -> None:
    server.reply = b"<html>busy</html>"

    with pytest.raises(LLMOutputInvalid, match="didn't send JSON"):
        make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_a_server_that_is_down_is_a_connection_error() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    llm = LocalLLM(f"http://127.0.0.1:{port}/v1", "qwen3-8b", timeout_s=5)

    with pytest.raises(ConnectionError):
        llm.extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_a_404_model_is_permanent(server: StubServer) -> None:
    server.status, server.reply = 404, {"error": {"message": "model 'qwen9' not found"}}

    with pytest.raises(PermanentError, match="404"):
        make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_a_5xx_is_retried_as_a_connection_error(server: StubServer) -> None:
    server.status, server.reply = 503, {"error": {"message": "Loading model"}}

    with pytest.raises(ConnectionError, match="503"):
        make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS)


def test_usage_is_read_from_the_reply(server: StubServer) -> None:
    server.reply = chat_reply(
        '{"importer_name": "x"}', usage={"prompt_tokens": 120, "completion_tokens": 30}
    )

    usage = make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS).usage

    assert (usage.model, usage.effort) == ("local:qwen3-8b", "none")
    assert (usage.input_tokens, usage.output_tokens) == (120, 30)
    assert (usage.cache_read_tokens, usage.cache_write_tokens) == (0, 0)
    assert usage.latency_ms > 0


def test_sampling_is_part_of_the_recorded_recipe(server: StubServer) -> None:
    llm = make_llm(server, sampling={"top_p": 0.8, "temperature": 0.7})

    usage = llm.extract(DOCUMENTS, Answer, INSTRUCTIONS).usage

    assert usage.effort == "none,temperature=0.7,top_p=0.8", (
        "tuning sampling changes the fingerprint"
    )


def test_missing_usage_counts_as_zero(server: StubServer) -> None:
    usage = make_llm(server).extract(DOCUMENTS, Answer, INSTRUCTIONS).usage

    assert (usage.input_tokens, usage.output_tokens) == (0, 0)


def test_a_non_http_url_is_refused() -> None:
    with pytest.raises(ValueError, match="http"):
        LocalLLM("file:///etc/passwd", "qwen3-8b")


def settings(provider: str) -> Settings:
    return Settings(
        anthropic_api_key="fake-key-for-tests",
        model="claude-opus-5-5",
        effort="medium",
        llm_provider=provider,
    )


@pytest.mark.parametrize(
    ("provider", "adapter"),
    [("fake", FakeLLM), ("saved", SavedLLM), ("local", LocalLLM), ("anthropic", AnthropicLLM)],
)
def test_main_picks_the_adapter_from_settings(provider: str, adapter: type) -> None:
    assert isinstance(build_llm(settings(provider)), adapter)


def test_main_refuses_an_unknown_provider() -> None:
    with pytest.raises(ValueError, match="openai"):
        build_llm(settings("openai"))
