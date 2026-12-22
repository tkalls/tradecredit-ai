"""The officer's two endpoints: what each refusal answers, and that a refusal changes nothing."""

from typing import Any

import pytest
from httpx2 import Response

from app.domain.application import ApplicationState
from tests.unit.desk import Desk

S = ApplicationState
FIX = {"field": "tax_id", "value": "SYN-TIN-1"}
REVIEW: dict[str, Any] = {"reason": "read it on page 1", "corrections": [FIX]}
CALL: dict[str, Any] = {"reason": "the bank confirmed", "outcome": "FUND"}
ENDPOINTS = [
    ("extraction-review", S.NEEDS_REVIEW_EXTRACTION, REVIEW),
    ("decision", S.NEEDS_REVIEW_DECISION, CALL),
]
each_endpoint = pytest.mark.parametrize(
    ("path", "state", "body"), ENDPOINTS, ids=["extraction-review", "decision"]
)


def desk_in(state: ApplicationState) -> tuple[Desk, int]:
    desk = Desk()
    desk.extract("tax_id")
    desk.refer()
    return desk, desk.add(state)


def post(
    desk: Desk, path: str, body: dict[str, Any], *, officer: str | None = "officer-1"
) -> Response:
    headers = {} if officer is None else {"X-Officer": officer}
    return desk.client().post(f"/applications/{path}", json=body, headers=headers)


def test_a_review_is_accepted_and_queued() -> None:
    desk, version = desk_in(S.NEEDS_REVIEW_EXTRACTION)

    response = post(desk, "app-1/extraction-review", {**REVIEW, "version": version})

    assert response.status_code == 202, "scoring happens later, in the worker"
    body = response.json()
    assert desk.queue.jobs == [(body["job_id"], "app-1")], "the ids sent back are real"
    assert desk.stored().state is S.SCORING


def test_a_decision_answers_with_what_was_recorded() -> None:
    desk, version = desk_in(S.NEEDS_REVIEW_DECISION)

    response = post(desk, "app-1/decision", {**CALL, "version": version})

    assert response.status_code == 200
    body = response.json()
    assert (body["outcome"], body["actor"]) == ("FUND", "officer-1")
    assert desk.stored().state is S.DECIDED


@each_endpoint
@pytest.mark.parametrize(
    "officer",
    [None, "", "   ", "worker", " Worker ", "x" * 81, "asha: DECIDED", "<b>asha</b>"],
    ids=["missing", "empty", "blank", "the worker", "Worker", "too long", "a colon", "markup"],
)
def test_without_a_usable_name_it_is_401(
    path: str, state: ApplicationState, body: dict[str, Any], officer: str | None
) -> None:
    desk, version = desk_in(state)

    response = post(desk, f"app-1/{path}", {**body, "version": version}, officer=officer)

    assert response.status_code == 401
    assert desk.stored().state is state, "nothing happened"


@pytest.mark.parametrize("name", ["Asha Mwinyi", "j.o'neil@bank.example", "officer-1"])
def test_ordinary_names_are_fine(name: str) -> None:
    desk, version = desk_in(S.NEEDS_REVIEW_DECISION)

    assert post(desk, "app-1/decision", {**CALL, "version": version}, officer=name).is_success
    assert desk.stored().history[-1].actor == name


@each_endpoint
def test_unknown_404_stale_409_wrong_state_409(
    path: str, state: ApplicationState, body: dict[str, Any]
) -> None:
    desk, version = desk_in(state)

    assert post(desk, f"app-9/{path}", {**body, "version": version}).status_code == 404
    stale = post(desk, f"app-1/{path}", {**body, "version": version - 1})
    assert (stale.status_code, "since you opened it" in stale.json()["detail"]) == (409, True)
    assert desk.stored().state is state, "a stale action changes nothing"

    assert post(desk, f"app-1/{path}", {**body, "version": version}).is_success
    again = post(desk, f"app-1/{path}", {**body, "version": version + 1})
    assert (again.status_code, "isn't waiting" in again.json()["detail"]) == (409, True)
    assert len(desk.stored().history) == version + 1, "one action, one line in the audit log"


@pytest.mark.parametrize(
    "change",
    [
        {"corrections": []},
        {"corrections": [{"field": "tax_id", "value": " "}]},
        {"corrections": [FIX, {"field": "tax_id_2", "value": "x"}]},
    ],
    ids=["unanswered", "blank", "unknown field"],
)
def test_a_bad_answer_is_422_and_names_the_field(change: dict[str, Any]) -> None:
    desk, version = desk_in(S.NEEDS_REVIEW_EXTRACTION)

    response = post(desk, "app-1/extraction-review", {**REVIEW, "version": version, **change})

    assert response.status_code == 422
    assert "tax_id" in response.json()["detail"]
    assert desk.stored().state is S.NEEDS_REVIEW_EXTRACTION, "nothing happened"


@pytest.mark.parametrize("reason", [" ", "read it\x00"], ids=["blank", "a NUL"])
@each_endpoint
def test_a_usable_reason_is_required(
    path: str, state: ApplicationState, body: dict[str, Any], reason: str
) -> None:
    desk, version = desk_in(state)

    response = post(desk, f"app-1/{path}", {**body, "version": version, "reason": reason})

    assert response.status_code == 422
    assert desk.stored().state is state, "nothing happened"
