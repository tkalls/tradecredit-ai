"""FakeLLM: canned answers and scripted failures for pipeline tests."""

from collections.abc import Sequence

import pytest
from pydantic import BaseModel

from app.adapters.fake_llm import FAKE_USAGE, FakeLLM
from app.domain.documents import ParsedDocument
from app.domain.ports import LLMOutputInvalid, LLMProvider

DOCUMENTS = [ParsedDocument(name="invoice.pdf", pages=("text",), parser="stub")]


class Answer(BaseModel):
    importer_name: str


class Other(BaseModel):
    total: float


def test_the_fake_returns_the_canned_answer() -> None:
    llm: LLMProvider = FakeLLM({"Answer": Answer(importer_name="Example Traders Ltd")})

    result = llm.extract(DOCUMENTS, Answer, "instructions")

    assert result.value == Answer(importer_name="Example Traders Ltd")
    assert result.usage == FAKE_USAGE


def test_the_fake_can_answer_with_a_function() -> None:
    def answer(documents: Sequence[ParsedDocument], schema: type[BaseModel], _: str) -> BaseModel:
        return Answer(importer_name=documents[0].name)

    result = FakeLLM(answer).extract(DOCUMENTS, Answer, "instructions")

    assert result.value.importer_name == "invoice.pdf", "the function sees the documents"


def test_the_fake_can_fail_before_it_succeeds() -> None:
    llm = FakeLLM({"Answer": Answer(importer_name="Example Traders Ltd")}, fail_times=2)

    for _ in range(2):
        with pytest.raises(LLMOutputInvalid):
            llm.extract(DOCUMENTS, Answer, "instructions")
    result = llm.extract(DOCUMENTS, Answer, "instructions")

    assert result.value.importer_name == "Example Traders Ltd", "the third try succeeds"
    assert llm.calls == 3


def test_the_fake_refuses_an_answer_of_the_wrong_schema() -> None:
    llm = FakeLLM({"Other": Answer(importer_name="Example Traders Ltd")})

    with pytest.raises(TypeError, match="Other"):
        llm.extract(DOCUMENTS, Other, "instructions")
