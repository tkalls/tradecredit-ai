"""A desk with one application on it, in any state, for the officer and read API tests.

The application is a real synthetic pack, read by a model that answers with the pack's own key.
"""

import json
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.fake_llm import FakeLLM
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
from app.domain.application import Application, ApplicationState
from app.domain.documents import StoredFile
from app.domain.evidence import FieldCheck, Verdict
from app.domain.extraction import ExtractedApplication
from app.domain.policy import Clause, Policy
from app.domain.ports import ExtractionRecord
from app.domain.score import Factor, HardStop, Outcome, ScoreResult
from app.services.decide import decide
from app.services.extract import extract_application
from tests.evals.answer_key import to_extracted

S = ApplicationState
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
PACK = Path(__file__).parents[3] / "data" / "synthetic" / "g3" / "tuning" / "pack-7-001"
APPLICANT = "Qevz-1976 Imports Ltd (synthetic)"
_FIELDS = json.loads((PACK / "expected.json").read_text(encoding="utf-8"))["fields"]
_NAMED = {"document": "application_form.pdf", "page": 1, "quote": f"Applicant: {APPLICANT}"}
# This pack's key is older than the applicant_name field.
KEY = to_extracted({**_FIELDS, "applicant_name": {"value": APPLICANT, **_NAMED}})
POLICY: Policy = {
    "2.3": Clause("2.3", "Request above the invoice", "We finance up to the invoice total."),
    "3.1": Clause("3.1", "Debt cover", "Income must cover the year's debt payments."),
    "3.7": Clause("3.7", "Facts we need", "An officer looks at a file with a fact missing."),
}
REFER = ScoreResult(
    "app-1",
    Outcome.REFER,
    71,
    hard_stops=(
        HardStop(
            "request_above_invoice",
            Outcome.REFER,
            "2.3",
            "The form asks for more than the invoice.",
            ("requested_amount", "invoice_total"),
        ),
    ),
    factors=(
        Factor(
            "debt_service_coverage",
            Decimal("1.67"),
            20,
            25,
            "3.1",
            "Operating income covers the year's debt payments 1.67 times.",
            ("operating_income", "annual_debt_service"),
        ),
    ),
    missing=(),
    version="1",
    scored_on=date(2026, 12, 22),
)
_READ = [S.PARSING, S.EXTRACTING]
PATHS = {
    S.RECEIVED: [],
    S.PARSING: [S.PARSING],
    S.EXTRACTING: _READ,
    S.NEEDS_REVIEW_EXTRACTION: [*_READ, S.NEEDS_REVIEW_EXTRACTION],
    S.SCORING: [*_READ, S.SCORING],
    S.DECIDING: [*_READ, S.SCORING, S.DECIDING],
    S.NEEDS_REVIEW_DECISION: [*_READ, S.SCORING, S.DECIDING, S.NEEDS_REVIEW_DECISION],
    S.DECIDED: [*_READ, S.SCORING, S.DECIDING, S.DECIDED],
    S.FAILED: [S.PARSING, S.FAILED],
}


@dataclass
class Desk:
    uow: InMemoryUnitOfWork = field(default_factory=InMemoryUnitOfWork)
    queue: InMemoryJobQueue = field(default_factory=InMemoryJobQueue)
    storage: InMemoryFileStorage = field(default_factory=InMemoryFileStorage)
    parsed: InMemoryParsedStore = field(default_factory=InMemoryParsedStore)
    extractions: InMemoryExtractionStore = field(default_factory=InMemoryExtractionStore)
    scores: InMemoryScoreStore = field(default_factory=InMemoryScoreStore)
    decisions: InMemoryDecisionStore = field(default_factory=InMemoryDecisionStore)

    def add(self, state: ApplicationState, id: str = "app-1") -> int:
        """Put an application in this state, moved there one step at a time. Returns its version."""
        application = Application(id)
        with self.uow:
            self.uow.applications.add(application)
            for to in PATHS[state]:
                application.move_to(to, actor="worker", reason="job job-1", at=NOW)
                self.uow.applications.save(application)
            self.uow.commit()
        return application.version

    def extract(
        self, *flagged: str, result: ExtractedApplication = KEY, alerts: tuple[FieldCheck, ...] = ()
    ) -> ExtractionRecord:
        """Store the pack, its text and its extraction, with these fields' checks failed."""
        for path in sorted(PACK.glob("*.pdf")):
            self.storage.put("app-1", StoredFile(path.name, path.read_bytes()))
        names = self.storage.names("app-1")
        documents = [PyMuPDFParser().parse(self.storage.get("app-1", name)) for name in names]
        self.parsed.put("app-1", documents)
        record = extract_application("app-1", documents, FakeLLM({"ExtractedApplication": result}))
        checks = [
            replace(check, verdict=Verdict.QUOTE_NOT_FOUND) if check.field in flagged else check
            for check in record.checks
        ]
        record = replace(record, checks=(*checks, *alerts))
        self.extractions.put(record)
        return record

    def refer(self) -> None:
        self.scores.put(REFER)
        self.decisions.put(decide(REFER, POLICY))

    def client(self) -> TestClient:
        return TestClient(
            create_app(
                Dependencies(
                    uow=self.uow,
                    queue=self.queue,
                    storage=self.storage,
                    parsed=self.parsed,
                    extractions=self.extractions,
                    scores=self.scores,
                    decisions=self.decisions,
                    pages=PyMuPDFPages(),
                    policy=POLICY,
                )
            )
        )

    def stored(self, id: str = "app-1") -> Application:
        with self.uow:
            return self.uow.applications.get(id)
