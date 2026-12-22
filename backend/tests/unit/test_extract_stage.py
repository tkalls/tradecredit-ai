"""The extract stage with FakeLLM and a stand-in for check_field, so it runs before Tobi types."""

import random
from collections.abc import Mapping
from typing import Any

import pytest

from app.adapters.fake_llm import FAKE_USAGE, FakeLLM
from app.adapters.memory import InMemoryExtractionStore, InMemoryParsedStore, InMemoryUnitOfWork
from app.domain.application import Application, ApplicationState
from app.domain.documents import ParsedDocument
from app.domain.evidence import FieldCheck, Verdict
from app.domain.extraction import Evidence, ExtractedApplication
from app.domain.ports import Job
from app.services.extract import INSTRUCTIONS, Checker, extract_step, fingerprint
from app.services.pipeline import RetryPolicy, run_job

S = ApplicationState
JOB = Job(id="job-1", application_id="app-1")
DOCUMENT = ParsedDocument("pack.pdf", ("every quote is on this page (synthetic)",), "pymupdf-test")


def seen(quote: str) -> dict[str, Any]:
    return {"confidence": 0.9, "evidence": {"document": "pack.pdf", "page": 1, "quote": quote}}


def text(value: str) -> dict[str, Any]:
    return {"value": value, **seen(value)}


def money(amount: str) -> dict[str, Any]:
    return {"amount": amount, "currency": "TZS", **seen(f"TZS {amount}")}


APPLICATION = ExtractedApplication.model_validate(
    {
        "applicant_name": text("Zyvq Imports Ltd (synthetic)"),
        "tax_id": text("SYN-TIN-1234"),
        "registration_number": text("SYN-REG-5521"),
        "supplier_name": text("Zyvq Trading Co (synthetic)"),
        "supplier_country": text("Qevzland"),
        "invoice_total": money("12500000.00"),
        "requested_amount": money("10000000.00"),
        "registration_date": {"value": "2019-03-20", **seen("20/03/2019")},
        "monthly_inflows": [money("4100000.00"), money("3900000.00")],
        "operating_income": money("2200000.00"),
        "annual_debt_service": money("800000.00"),
        "current_assets": money("6000000.00"),
        "current_liabilities": money("3000000.00"),
        "cash_margin": money("1000000.00"),
        "facility_type": text("Letter of credit"),
        "tenor_days": {"value": 90, **seen("90 days")},
        "incoterm": {"value": None, "confidence": 0.0, "evidence": None},
    }
)


def colette(*bad: str) -> Checker:
    """A stand-in for check_field: QUOTE_NOT_FOUND for the named fields, else OK or ABSENT."""

    def check(
        name: str,
        value_text: str | None,
        evidence: Evidence | None,
        documents: Mapping[str, ParsedDocument],
    ) -> FieldCheck:
        if name in bad:
            return FieldCheck(name, Verdict.QUOTE_NOT_FOUND)
        return FieldCheck(name, Verdict.OK if evidence else Verdict.ABSENT)

    return check


def cook(llm: FakeLLM, check: Checker) -> tuple[S, Application, InMemoryExtractionStore]:
    """Run one job from RECEIVED with a parse step that only moves on, and the real extract step."""
    uow, parsed, store = InMemoryUnitOfWork(), InMemoryParsedStore(), InMemoryExtractionStore()
    with uow:
        uow.applications.add(Application(id=JOB.application_id))
        uow.commit()
    parsed.put(JOB.application_id, [DOCUMENT])
    steps = {
        S.PARSING: lambda application_id: S.EXTRACTING,
        S.EXTRACTING: extract_step(parsed, llm, store, check),
    }

    report = run_job(JOB, uow, steps, RetryPolicy(), sleep=lambda _: None, rng=random.Random(7))  # noqa: S311

    with uow:
        return report.final_state, uow.applications.get(JOB.application_id), store


def test_all_fields_ok_goes_to_scoring() -> None:
    final, _, _ = cook(FakeLLM({"ExtractedApplication": APPLICATION}), colette())

    assert final is S.SCORING, "every check OK or ABSENT (incoterm) passes the evidence check"


def test_one_bad_quote_goes_to_review_and_names_the_field() -> None:
    llm = FakeLLM({"ExtractedApplication": APPLICATION})

    final, application, _ = cook(llm, colette("tax_id"))

    assert final is S.NEEDS_REVIEW_EXTRACTION, "a field we can't point to goes to a reviewer"
    reason = application.history[-1].reason
    assert "tax_id QUOTE_NOT_FOUND" in reason, "the audit reason names the field and why"
    assert "registration_number" not in reason, "and only the fields that failed"
    assert llm.calls == 1, "a failed check is a routing decision, never retried"


def test_two_fields_on_one_line_go_to_review() -> None:
    def colette_with_spans(
        name: str,
        value_text: str | None,
        evidence: Evidence | None,
        documents: Mapping[str, ParsedDocument],
    ) -> FieldCheck:
        if evidence is None:
            return FieldCheck(name, Verdict.ABSENT)
        start = 0 if name in ("tax_id", "registration_number") else 100 + 20 * len(name)
        return FieldCheck(name, Verdict.OK, (start, start + 10))

    final, application, _ = cook(FakeLLM({"ExtractedApplication": APPLICATION}), colette_with_spans)

    assert final is S.NEEDS_REVIEW_EXTRACTION, "a borrowed value is caught side by side (rule 4)"
    reason = application.history[-1].reason
    assert "tax_id SHARED_QUOTE" in reason and "registration_number SHARED_QUOTE" in reason


def test_the_record_is_stored_with_usage_and_fingerprint() -> None:
    _, _, store = cook(FakeLLM({"ExtractedApplication": APPLICATION}), colette())

    record = store.get(JOB.application_id)

    assert record.result == APPLICATION, "what the LLM read"
    assert record.usage == FAKE_USAGE, "what the call cost, and which model and effort"
    assert record.fingerprint == fingerprint("fake", "none", "pymupdf-test", INSTRUCTIONS), (
        "schema, prompt, model, effort and parser"
    )
    assert len(record.checks) == 18, "16 fields plus one check per monthly inflow (two)"


def test_every_field_is_checked_with_its_value_as_text() -> None:
    calls: dict[str, str | None] = {}

    def recording(
        name: str,
        value_text: str | None,
        evidence: Evidence | None,
        documents: Mapping[str, ParsedDocument],
    ) -> FieldCheck:
        assert documents == {"pack.pdf": DOCUMENT}, "the checker gets the documents by name"
        calls[name] = value_text
        return FieldCheck(name, Verdict.OK)

    cook(FakeLLM({"ExtractedApplication": APPLICATION}), recording)

    assert {k: calls[k] for k in ("tax_id", "invoice_total", "tenor_days", "incoterm")} == {
        "tax_id": "SYN-TIN-1234",
        "invoice_total": "12500000.00",
        "tenor_days": "90",
        "incoterm": None,
    }, "text as is, money as plain digits, an int as digits, a missing value as None"
    assert calls["registration_date"] == "20/03/2019", "a date as dd/mm/yyyy, as the packs print"
    assert (calls["monthly_inflows[0]"], calls["monthly_inflows[1]"]) == (
        "4100000.00",
        "3900000.00",
    ), "each monthly inflow is checked on its own"


@pytest.mark.parametrize(
    "changed",
    [
        ("other-model", "none", "pymupdf-test", INSTRUCTIONS),
        ("fake", "high", "pymupdf-test", INSTRUCTIONS),
        ("fake", "none", "pymupdf-9", INSTRUCTIONS),
        ("fake", "none", "pymupdf-test", INSTRUCTIONS + "Quote carefully.\n"),
    ],
    ids=["model", "effort", "parser", "prompt"],
)
def test_the_fingerprint_changes_when_the_prompt_changes(changed: tuple[str, ...]) -> None:
    before = fingerprint("fake", "none", "pymupdf-test", INSTRUCTIONS)

    assert fingerprint(*changed) != before, "a different recipe gets a different fingerprint"
    assert fingerprint("fake", "none", "pymupdf-test", INSTRUCTIONS) == before, "and the same one"
    assert len(before) == 12 and int(before, 16) >= 0, "12 hex characters"


def test_invalid_llm_output_is_retried_then_fails() -> None:
    llm = FakeLLM({"ExtractedApplication": APPLICATION}, fail_times=3)

    final, application, store = cook(llm, colette())

    assert final is S.FAILED, "three invalid answers use up the three attempts"
    assert llm.calls == 3, "LLMOutputInvalid is retried inside the stage"
    assert "FakeLLM was told to fail" in application.history[-1].reason, "the error is logged"
    with pytest.raises(KeyError):
        store.get(JOB.application_id)
