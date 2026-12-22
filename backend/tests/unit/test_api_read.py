"""GET endpoints: an application in every state, the queue, and pictures of its pages."""

from dataclasses import replace
from typing import Any

import pymupdf
import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.memory import InMemoryFileStorage
from app.adapters.pymupdf_pages import LONGEST_SIDE, PyMuPDFPages
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.api.places import Pack
from app.api.schemas import PlaceOut
from app.domain.application import ApplicationState
from app.domain.documents import ParsedDocument, StoredFile
from app.domain.evidence import FieldCheck, Verdict
from app.domain.extraction import ExtractedApplication
from app.services.decide import decide, decide_step
from app.services.extract import extract_step
from app.services.pipeline import RetryPolicy, parse_step
from app.workers.loop import Worker
from tests.unit.desk import APPLICANT, KEY, NOW, PACK, POLICY, REFER, Desk

S = ApplicationState
OFFICER = {"X-Officer": "officer-1"}
PDFS = sorted(path.name for path in PACK.glob("*.pdf"))


def misread(name: str, **evidence: object) -> ExtractedApplication:
    """The answer key with one field's evidence changed."""
    answers = KEY.model_dump()
    answers[name]["evidence"] |= evidence
    return ExtractedApplication.model_validate(answers)


def read(desk: Desk, state: ApplicationState = S.NEEDS_REVIEW_EXTRACTION) -> dict[str, Any]:
    desk.add(state)
    response = desk.client().get("/applications/app-1")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def field(body: dict[str, Any], name: str) -> dict[str, Any]:
    (found,) = [field for field in body["fields"] if field["name"] == name]
    return dict(found)


@pytest.mark.parametrize("state", list(S))
def test_an_application_can_be_read_in_every_state(state: ApplicationState) -> None:
    desk = Desk()
    extracted = state not in {S.RECEIVED, S.PARSING, S.EXTRACTING, S.FAILED}
    decided = state in {S.NEEDS_REVIEW_DECISION, S.DECIDED}
    if extracted:
        desk.extract()
    if decided:
        desk.refer()

    body = read(desk, state)

    assert (body["state"], body["version"]) == (state, len(body["history"]))
    assert bool(body["documents"]) == bool(body["fields"]) == extracted, "empty until it has run"
    assert (body["score"] is not None) == (body["decision"] is not None) == decided
    (row,) = desk.client().get("/applications").json()["items"]
    assert (row["state"], row["applicant_name"]) == (state, APPLICANT if extracted else None)
    assert row["outcome"] == ("REFER" if decided else None)


def test_a_field_shows_its_value_its_check_and_its_line() -> None:
    desk = Desk()
    desk.extract("tax_id")

    body = read(desk)

    total = field(body, "invoice_total")
    (box,) = total["place"].pop("boxes")
    assert 0 < box["x0"] < box["x1"] < 1 and 0 < box["y0"] < box["y1"] < 1, "its line is boxed"
    assert total == {
        "name": "invoice_total",
        "label": "Invoice total",
        "kind": "money",
        "value": "47800.00",
        "currency": "USD",
        "verdict": "OK",
        "needs_review": False,
        "place": {"document": "proforma_invoice.pdf", "page": 1, "quote": "Total: USD 47,800.00"},
        "corrected": None,
    }
    assert field(body, "registration_date")["value"] == "2013-10-19"
    assert (field(body, "tenor_days")["kind"], field(body, "tenor_days")["value"]) == ("int", "180")
    assert field(body, "tax_id")["needs_review"], "its check failed"
    assert body["documents"] == [{"name": name, "pages": 1} for name in PDFS]
    assert [f["label"] for f in body["fields"] if f["name"].startswith("monthly")] == [
        f"Bank inflow, {month} 2026" for month in ("May", "Jun", "Jul", "Aug", "Sep", "Oct")
    ], "the month comes from the row the amount is on"


@pytest.mark.parametrize(
    ("text", "quote", "month"),
    [
        ("May 2026\n90.00\n100.00\n", "100.00", "May 2026"),
        ("MAY 2026 80.00\nJUNE 2026 TZS 90.00 100.00", "100.00", "Jun 2026"),
        ("September 2026  100.00", "September 2026 100.00", "Sep 2026"),
        ("Account opened May 2026\nOther credits 100.00", "100.00", None),
        ("Total 100.00", "100.00", None),
        ("May 2026 90.00", "100.00", None),
    ],
    ids=["columns between", "nearest row", "in the quote", "words between", "no month", "no quote"],
)
def test_a_month_is_named_only_if_its_row_says_so(text: str, quote: str, month: str | None) -> None:
    documents = [ParsedDocument("bank.pdf", (text,), "test")]
    pack = Pack("app-1", InMemoryFileStorage(), PyMuPDFPages(), documents)

    place = PlaceOut(document="bank.pdf", page=1, quote=quote, boxes=[])

    assert pack.month(place) == month


def test_a_corrected_field_shows_the_officers_value_and_name() -> None:
    desk = Desk()
    record = desk.extract("tax_id")
    version = read(desk)["version"]
    answer = {"field": "tax_id", "value": "SYN-TIN-9", "currency": None}

    desk.client().post(
        "/applications/app-1/extraction-review",
        json={"version": version, "reason": "typed from page 1", "corrections": [answer]},
        headers=OFFICER,
    )

    tax_id = field(desk.client().get("/applications/app-1").json(), "tax_id")
    assert (tax_id["value"], tax_id["needs_review"]) == ("SYN-TIN-9", False)
    assert tax_id["corrected"]["actor"] == "officer-1"
    assert tax_id["corrected"]["reason"] == "typed from page 1"
    assert tax_id["verdict"] == "QUOTE_NOT_FOUND", "what the check said is still there"
    assert desk.extractions.get("app-1") == record, "and so is what the model read"


def test_a_field_opens_on_the_page_the_check_settled_on() -> None:
    desk = Desk()
    desk.extract(result=misread("invoice_total", page=4))

    place = field(read(desk), "invoice_total")["place"]

    assert (place["page"], len(place["boxes"])) == (1, 1), "the model said page 4 of 1"


@pytest.mark.parametrize("document", ["invoice_v2.pdf", "../../etc/passwd"])
def test_a_quote_from_a_file_that_is_not_there_has_no_box(document: str) -> None:
    desk = Desk()
    desk.extract(result=misread("invoice_total", document=document))

    total = field(read(desk), "invoice_total")

    assert (total["place"]["document"], total["place"]["boxes"]) == (document, [])
    assert total["needs_review"]


def test_a_failed_check_wins_over_a_passed_one_on_the_same_field() -> None:
    desk = Desk()
    desk.extract(alerts=(FieldCheck("tenor_days", Verdict.VALUE_NOT_IN_QUOTE),))

    tenor = field(read(desk), "tenor_days")

    assert (tenor["verdict"], tenor["needs_review"]) == ("VALUE_NOT_IN_QUOTE", True)


def test_a_month_only_a_check_knows_about_is_a_blank_field() -> None:
    desk = Desk()
    desk.extract(alerts=(FieldCheck("monthly_inflows[6]", Verdict.QUOTE_NOT_FOUND),))

    month = field(read(desk), "monthly_inflows[6]")

    assert (month["label"], month["kind"]) == ("Bank inflow, month 7", "money")
    assert (month["value"], month["place"], month["needs_review"]) == (None, None, True)


def test_a_check_that_is_not_about_a_field_is_an_alert() -> None:
    desk = Desk()
    text = PyMuPDFParser().parse(StoredFile("x.pdf", (PACK / PDFS[1]).read_bytes())).pages[0]
    start = text.index("Closing")
    span = (start, start + 3)
    note = FieldCheck("addressed_to_model", Verdict.ADDRESSED_TO_MODEL, span, 1, PDFS[1])
    desk.extract(alerts=(note, FieldCheck("month_order", Verdict.STITCHED)))

    body = read(desk)

    first, second = body["alerts"]
    assert "written to an AI" in first["message"]
    assert (first["place"]["quote"], len(first["place"]["boxes"])) == ("Closing balance", 1), (
        "the whole line, boxed"
    )
    assert (second["message"], second["place"]) == (
        "Look at this before you confirm anything: stitched.",
        None,
    ), "a check nobody wrote words for still shows up"
    assert not any(f["needs_review"] for f in body["fields"]), "no field to answer"


def test_a_decision_carries_the_policys_words_and_the_officers_call() -> None:
    desk = Desk()
    desk.extract()
    desk.refer()
    body = read(desk, S.NEEDS_REVIEW_DECISION)

    assert body["score"]["factors"][0]["label"] == "Debt service coverage"
    assert body["score"]["factors"][0]["value"] == "1.67"
    assert body["score"]["hard_stops"][0]["fields"] == ["requested_amount", "invoice_total"]
    decision = body["decision"]
    assert (decision["proposed"], decision["final"], decision["override"]) == ("REFER", None, None)
    reason, clause = decision["reasons"][0], POLICY["2.3"]
    assert (reason["clause_title"], reason["clause_text"]) == (clause.title, clause.text)

    call = {"version": body["version"], "reason": "the bank confirmed", "outcome": "FUND"}
    desk.client().post("/applications/app-1/decision", json=call, headers=OFFICER)

    after = desk.client().get("/applications/app-1").json()["decision"]
    assert (after["proposed"], after["final"]) == ("REFER", "FUND"), "both answers are on record"
    assert (after["override"]["actor"], after["memo"]) == ("officer-1", decision["memo"])
    (row,) = desk.client().get("/applications").json()["items"]
    assert row["outcome"] == "FUND", "the queue shows the final answer"


def test_a_reason_only_points_at_fields_the_application_has() -> None:
    desk = Desk()
    desk.extract(result=KEY.model_copy(update={"monthly_inflows": []}))
    inflows = replace(
        REFER.factors[0], value=None, points=0, fields=("monthly_inflows", "requested_amount")
    )
    score = replace(REFER, factors=(inflows,), missing=("monthly_inflows",))
    desk.scores.put(score)
    desk.decisions.put(decide(score, POLICY))

    body = read(desk, S.NEEDS_REVIEW_DECISION)

    assert body["score"]["missing"] == ["monthly_inflows"]
    assert body["score"]["factors"][0]["fields"] == ["requested_amount"]
    assert body["decision"]["reasons"][1]["fields"] == [], "no month to open"


def test_a_clause_dropped_from_the_policy_does_not_hide_the_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk = Desk()
    desk.refer()
    monkeypatch.setattr("tests.unit.desk.POLICY", {})

    reason = read(desk, S.NEEDS_REVIEW_DECISION)["decision"]["reasons"][0]

    assert (reason["clause"], reason["clause_title"]) == ("2.3", "Clause 2.3")


def test_the_queue_is_newest_first_and_survives_blanks() -> None:
    desk = Desk()
    desk.extract()
    desk.add(S.NEEDS_REVIEW_EXTRACTION)
    desk.add(S.PARSING, "app-2")
    desk.add(S.RECEIVED, "app-3")

    rows = desk.client().get("/applications").json()["items"]

    assert [row["id"] for row in rows] == ["app-3", "app-2", "app-1"]
    assert rows[0]["updated_at"] is None, "it hasn't moved yet"
    assert (rows[1]["applicant_name"], rows[1]["requested"]) == (None, None), "nothing read yet"
    assert rows[2]["requested"] == {"amount": "47800.00", "currency": "USD"}
    assert rows[2]["updated_at"] == NOW.isoformat().replace("+00:00", "Z")


def test_a_page_is_a_picture_only_the_browser_may_keep() -> None:
    desk = Desk()
    desk.extract()

    response = desk.client().get(f"/applications/app-1/documents/{PDFS[0]}/pages/1")

    assert (response.status_code, response.headers["content-type"]) == (200, "image/png")
    assert response.headers["cache-control"] == "private, max-age=300"
    assert pymupdf.Pixmap(response.content).height == LONGEST_SIDE


@pytest.mark.parametrize(
    "path",
    [
        f"app-9/documents/{PDFS[0]}/pages/1",
        "app-1/documents/missing.pdf/pages/1",
        "app-1/documents/..%2F..%2Fsecret.pdf/pages/1",
        "app-1/documents/..secret.pdf/pages/1",
        "app-1/documents/statement.csv/pages/1",
        *(f"app-1/documents/{PDFS[0]}/pages/{page}" for page in ("0", "2", "-1", "one", "²")),
        f"app-1/documents/{PDFS[0]}/pages/{'9' * 5000}",
    ],
    ids=lambda path: path[:60],
)
def test_a_page_that_does_not_exist_is_404(path: str) -> None:
    desk = Desk()
    desk.extract()
    desk.storage.put("app-1", StoredFile("statement.csv", b"May 2026,100.00"))

    assert desk.client().get(f"/applications/{path}").status_code == 404


def test_an_unknown_application_is_404() -> None:
    assert Desk().client().get("/applications/app-9").status_code == 404


def test_from_upload_to_decided_with_an_officer_at_both_stops() -> None:
    desk = Desk()
    client = desk.client()
    files = [("files", (name, (PACK / name).read_bytes())) for name in PDFS]
    url = f"/applications/{client.post('/applications', files=files).json()['application_id']}"

    def score(application_id: str) -> ApplicationState:
        desk.scores.put(replace(REFER, application_id=application_id))
        return S.DECIDING

    llm = FakeLLM({"ExtractedApplication": misread("tax_id", quote="TIN: SYN-TIN-247-653-Q")})
    steps = {
        S.PARSING: parse_step(desk.storage, PyMuPDFParser(), desk.parsed),
        S.EXTRACTING: extract_step(desk.parsed, llm, desk.extractions),
        S.SCORING: score,
        S.DECIDING: decide_step(desk.scores, desk.decisions, POLICY),
    }
    worker = Worker(desk.queue, desk.uow, steps, RetryPolicy())

    worker.run_once()
    body = client.get(url).json()
    assert body["state"] == S.NEEDS_REVIEW_EXTRACTION, "one quote isn't on the page"
    flagged = [f for f in body["fields"] if f["needs_review"]]
    assert [f["name"] for f in flagged] == ["tax_id"]

    answers = [{"field": f["name"], "value": f["value"], "currency": None} for f in flagged]
    review = {"version": body["version"], "reason": "it's on page 1", "corrections": answers}
    assert client.post(f"{url}/extraction-review", json=review, headers=OFFICER).status_code == 202

    worker.run_once()
    body = client.get(url).json()
    assert body["state"] == S.NEEDS_REVIEW_DECISION, "the scorecard said Refer"

    call = {"version": body["version"], "reason": "too much for one invoice", "outcome": "DECLINE"}
    assert client.post(f"{url}/decision", json=call, headers=OFFICER).status_code == 200

    body = client.get(url).json()
    assert (body["state"], body["decision"]["final"]) == ("DECIDED", "DECLINE")
    assert [entry["actor"] for entry in body["history"]] == [
        "worker", "worker", "worker", "officer-1", "worker", "worker", "officer-1",
    ]  # fmt: skip
