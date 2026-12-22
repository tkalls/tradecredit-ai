"""A saved answer comes back for its own documents only, and says that it was saved."""

import json
from pathlib import Path

import pytest

from app.adapters.fake_llm import FAKE_USAGE
from app.adapters.saved_llm import SavedLLM, saved_answer
from app.domain.documents import ParsedDocument
from app.domain.errors import PermanentError
from app.domain.extraction import ExtractedApplication
from app.domain.ports import LLMResult
from tests.evals.answer_key import to_extracted

FORM = ParsedDocument("form.pdf", ("Amount requested: USD 48,000.00",), "test")
INVOICE = ParsedDocument("invoice.pdf", ("Total: USD 42,000.00",), "test")
TAX_ID = {"value": "SYN-TIN-1", "document": "form.pdf", "page": 1, "quote": "TIN: SYN-TIN-1"}
ANSWER = to_extracted({"tax_id": TAX_ID})


@pytest.fixture
def llm(tmp_path: Path) -> SavedLLM:
    saved = saved_answer([FORM, INVOICE], LLMResult(ANSWER, FAKE_USAGE))
    (tmp_path / "refer.json").write_text(json.dumps(saved), encoding="utf-8")
    return SavedLLM(tmp_path)


def test_the_answer_comes_back_whatever_order_the_files_were_uploaded_in(llm: SavedLLM) -> None:
    result = llm.extract([INVOICE, FORM], ExtractedApplication, "read this")

    assert result.value == ANSWER
    assert result.usage.model == "saved:fake", "a record made from it can't pass for a live run"


@pytest.mark.parametrize(
    "documents",
    [[FORM], [FORM, ParsedDocument("invoice.pdf", ("Total: USD 48,000.00",), "test")]],
    ids=["a file short", "one figure edited"],
)
def test_other_documents_fail_at_once_instead_of_getting_someone_elses_answer(
    llm: SavedLLM, documents: list[ParsedDocument]
) -> None:
    with pytest.raises(PermanentError, match="no saved answer"):
        llm.extract(documents, ExtractedApplication, "read this")
