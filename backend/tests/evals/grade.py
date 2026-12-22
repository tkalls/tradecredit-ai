"""Grade extracted fields against the brief 05 answer keys (brief 07).

Extracted fields are dicts shaped like the brief 04 schema (`model_dump(mode="json")`), e.g.
`{"amount", "currency", "confidence", "evidence"}`. Answer-key entries are the flat dicts in
`expected.json`, e.g. `{"amount", "currency", "document", "page", "quote"}`, or `{"value": None}`
for a field the pack doesn't contain. Only the value is graded here; the evidence is brief 06's.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Literal

Kind = Literal["money", "date", "id", "name", "enum", "int"]
Group = Literal["hard_stop", "factor_input", "other"]


class Outcome(StrEnum):
    CORRECT = "correct"
    WRONG = "wrong"
    MISSED = "missed"  # null where a value was expected
    INVENTED = "invented"  # a value where null was expected; on a hard stop it hides the stop


FIELDS: dict[str, tuple[Kind, Group]] = {
    "applicant_name": ("name", "other"),
    "tax_id": ("id", "hard_stop"),
    "registration_number": ("id", "hard_stop"),
    "supplier_name": ("name", "hard_stop"),
    "supplier_country": ("name", "hard_stop"),
    "invoice_total": ("money", "hard_stop"),
    "requested_amount": ("money", "hard_stop"),
    "registration_date": ("date", "factor_input"),
    "monthly_inflows": ("money", "factor_input"),
    "operating_income": ("money", "factor_input"),
    "annual_debt_service": ("money", "factor_input"),
    "current_assets": ("money", "factor_input"),
    "current_liabilities": ("money", "factor_input"),
    "cash_margin": ("money", "factor_input"),
    "facility_type": ("enum", "other"),
    "tenor_days": ("int", "other"),
    "incoterm": ("enum", "other"),
}
ABSENT: Mapping[str, Any] = {"value": None}


@dataclass(frozen=True)
class Grade:
    field: str  # "monthly_inflows[2]" for the third month
    group: Group
    outcome: Outcome
    expected: str | None
    got: str | None
    document: str | None


def _value(kind: Kind, entry: Mapping[str, Any]) -> Any:
    if kind == "money":
        amount = entry.get("amount")
        return None if amount is None else (amount, entry.get("currency"))
    return entry.get("value")


def _decimal(raw: Any) -> Decimal | None:
    try:
        return Decimal(str(raw))
    except InvalidOperation:
        return None


def _iso(raw: Any) -> date | None:
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        return None


def _fold(raw: Any) -> str:
    return " ".join(str(raw).casefold().split())


def _name(raw: Any) -> str:
    # The generator tags every invented name "(synthetic)"; the tag marks test data, it isn't
    # part of the company's name, so leaving it out is not a wrong answer (Tobi, 1 Dec).
    return _fold(re.sub(r"\s*\(synthetic\)\s*$", "", str(raw), flags=re.IGNORECASE))


def _same(kind: Kind, expected: Any, got: Any, also_accept: list[str]) -> bool:
    match kind:
        case "money":
            return bool(_decimal(expected[0]) == _decimal(got[0]) and expected[1] == got[1])
        case "date":
            return _iso(expected) == _iso(got)
        case "id":
            return "".join(str(expected).split()) == "".join(str(got).split())
        case "name":
            return _name(got) in {_name(name) for name in [expected, *also_accept]}
        case "enum":
            # The answer keys hold display text ("Letter of credit"), so case is not a fact.
            return _fold(expected) == _fold(got)
        case _:
            return bool(expected == got)


def _show(kind: Kind, value: Any) -> str | None:
    if value is None:
        return None
    return f"{value[1]} {value[0]}" if kind == "money" else str(value)


def _grade_one(
    name: str, kind: Kind, group: Group, got: Mapping[str, Any], expected: Mapping[str, Any]
) -> Grade:
    want, have = _value(kind, expected), _value(kind, got)
    if want is None:
        outcome = Outcome.CORRECT if have is None else Outcome.INVENTED
    elif have is None:
        outcome = Outcome.MISSED
    elif _same(kind, want, have, expected.get("also_accept", [])):
        outcome = Outcome.CORRECT
    else:
        outcome = Outcome.WRONG
    evidence = got.get("evidence") or {}
    document = expected.get("document") or evidence.get("document")
    return Grade(name, group, outcome, _show(kind, want), _show(kind, have), document)


def grade_field(name: str, got: Any, expected: Any) -> list[Grade]:
    """Grade one extracted field against its answer-key entry; a list field grades per item."""
    kind, group = FIELDS[name]
    if not isinstance(expected, list) and not isinstance(got, list):
        return [_grade_one(name, kind, group, got or {}, expected)]
    want = expected if isinstance(expected, list) else []
    have = got if isinstance(got, list) else []
    if not want and not have:
        return [_grade_one(name, kind, group, {}, ABSENT)]
    return [
        _grade_one(
            f"{name}[{index}]",
            kind,
            group,
            have[index] if index < len(have) else {},
            want[index] if index < len(want) else ABSENT,
        )
        for index in range(max(len(want), len(have)))
    ]


def grade_pack(extracted: Mapping[str, Any], expected: Mapping[str, Any]) -> list[Grade]:
    """Grade every schema field of one extraction against an answer key's `fields`.

    applicant_name joined the schema after the G3 keys were written. A key without it says nothing
    about it, so it isn't graded there; every other field a key leaves out counts as absent.
    """
    return [
        grade
        for name in FIELDS
        if name in expected or name != "applicant_name"
        for grade in grade_field(name, extracted.get(name), expected.get(name, ABSENT))
    ]
