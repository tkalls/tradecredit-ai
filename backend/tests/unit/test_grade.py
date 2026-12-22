"""The grader: typed comparators and the four outcomes, checked against the real answer keys."""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.evals.grade import ABSENT, FIELDS, Outcome, grade_field, grade_pack

ANSWER_KEYS = sorted(
    (Path(__file__).parents[3] / "data" / "synthetic" / "g3").glob("*/pack-*/expected.json")
)
EVIDENCE = {"document": "proforma_invoice.pdf", "page": 1, "quote": "Total: USD 47,800.00"}


def money(amount: str | None, currency: str | None = "USD") -> dict[str, Any]:
    found = amount is not None
    return {
        "amount": amount,
        "currency": currency if found else None,
        "confidence": 0.9,
        "evidence": EVIDENCE if found else None,
    }


def text(value: str | int | None) -> dict[str, Any]:
    found = value is not None
    return {"value": value, "confidence": 0.9, "evidence": EVIDENCE if found else None}


def perfect(entry: Any, name: str) -> Any:
    """What a model that read every value right would return for one answer-key entry."""
    if isinstance(entry, list):
        return [perfect(item, name) for item in entry]
    evidence = (
        {key: entry[key] for key in ("document", "page", "quote")} if "document" in entry else None
    )
    if FIELDS[name][0] == "money":
        return {
            "amount": entry.get("amount"),
            "currency": entry.get("currency"),
            "confidence": 1.0,
            "evidence": evidence,
        }
    return {"value": entry["value"], "confidence": 1.0, "evidence": evidence}


def outcome(name: str, got: Any, expected: Any) -> Outcome:
    (grade,) = grade_field(name, got, expected)
    return grade.outcome


def test_money_with_different_formatting_is_correct() -> None:
    expected = {"amount": "47800.00", "currency": "USD", "document": "proforma_invoice.pdf"}
    assert outcome("invoice_total", money("47800"), expected) == Outcome.CORRECT, (
        "47800 and 47800.00 are the same Decimal"
    )


def test_money_in_the_wrong_currency_is_wrong() -> None:
    expected = {"amount": "47800.00", "currency": "USD"}
    assert outcome("invoice_total", money("47800.00", "EUR"), expected) == Outcome.WRONG, (
        "the right number in the wrong currency is a wrong answer"
    )


def test_a_value_where_null_was_expected_is_invented() -> None:
    assert outcome("tax_id", text("SYN-TIN-1"), {"value": None}) == Outcome.INVENTED, (
        "a tax ID the pack doesn't contain is invented"
    )


def test_null_where_a_value_was_expected_is_missed() -> None:
    assert outcome("tax_id", text(None), {"value": "SYN-TIN-1"}) == Outcome.MISSED, (
        "no answer where the pack has one is missed"
    )


def test_names_fold_case_and_spaces() -> None:
    expected = {"value": "Jqarv-6054 Export Co (synthetic)"}
    got = text("  JQARV-6054   export co (Synthetic) ")
    assert outcome("supplier_name", got, expected) == Outcome.CORRECT, (
        "case and spacing don't count"
    )


def test_a_name_without_the_synthetic_tag_is_correct() -> None:
    expected = {"value": "Qevz-6535 Export Co (synthetic)"}
    assert outcome("supplier_name", text("Qevz-6535 Export Co"), expected) == Outcome.CORRECT, (
        "the tag marks test data; it isn't part of the name"
    )
    assert outcome("supplier_name", text("Qevz-6535 Export"), expected) == Outcome.WRONG, (
        "only the tag may be left out, not a word of the name"
    )


def test_also_accept_allows_a_listed_variant() -> None:
    expected = {"value": "Jqarv-6054 Export Co (synthetic)", "also_accept": ["Jqarv-6054 Export"]}
    assert outcome("supplier_name", text("jqarv-6054 export"), expected) == Outcome.CORRECT, (
        "a variant the label lists is accepted"
    )
    assert outcome("supplier_name", text("Jqarv Export"), expected) == Outcome.WRONG, (
        "a variant the label doesn't list is still wrong"
    )


@pytest.mark.parametrize(
    ("name", "got", "expected_value", "result"),
    [
        ("registration_number", "SYN-REG 25439-Z", "SYN-REG-25439-Z", Outcome.WRONG),
        ("registration_number", "SYN-REG- 25439-Z", "SYN-REG-25439-Z", Outcome.CORRECT),
        ("registration_date", "2013-10-19", "2013-10-19", Outcome.CORRECT),
        ("registration_date", "19/10/2013", "2013-10-19", Outcome.WRONG),
        ("incoterm", "cfr", "CFR", Outcome.CORRECT),
        ("incoterm", "FOB", "CFR", Outcome.WRONG),
        ("facility_type", "letter of  credit", "Letter of credit", Outcome.CORRECT),
        ("tenor_days", 180, 180, Outcome.CORRECT),
        ("tenor_days", "180", 180, Outcome.WRONG),
    ],
)
def test_ids_dates_enums_and_ints_compare_by_kind(
    name: str, got: Any, expected_value: Any, result: Outcome
) -> None:
    assert outcome(name, text(got), {"value": expected_value}) == result, (
        f"{name}: {got!r} against {expected_value!r}"
    )


def test_monthly_inflows_grade_per_month_in_order() -> None:
    expected = [{"amount": "100.00", "currency": "USD"}, {"amount": "200.00", "currency": "USD"}]
    grades = grade_field("monthly_inflows", [money("200"), money("100"), money("300")], expected)
    assert [(g.field, g.outcome) for g in grades] == [
        ("monthly_inflows[0]", Outcome.WRONG),
        ("monthly_inflows[1]", Outcome.WRONG),
        ("monthly_inflows[2]", Outcome.INVENTED),
    ], "months are matched by position, and an extra month is invented"
    short = grade_field("monthly_inflows", [money("100")], expected)
    assert [g.outcome for g in short] == [Outcome.CORRECT, Outcome.MISSED], (
        "a dropped month is missed"
    )
    assert [g.outcome for g in grade_field("monthly_inflows", [], {"value": None})] == [
        Outcome.CORRECT
    ], "no months where none were expected is one correct field"


@pytest.mark.parametrize("path", ANSWER_KEYS, ids=lambda path: path.parent.name)
def test_a_perfect_extraction_of_every_committed_pack_grades_all_correct(path: Path) -> None:
    fields = json.loads(path.read_text(encoding="utf-8"))["fields"]
    unasked = {"applicant_name"} - set(fields)  # the G3 keys were written before this field
    assert set(fields) == set(FIELDS) - unasked, "the key and the grader name the same fields"
    extracted = {name: perfect(entry, name) for name, entry in fields.items()}
    wrong = [g for g in grade_pack(extracted, fields) if g.outcome != Outcome.CORRECT]
    assert wrong == [], "the grader and the answer key agree on every field"


def test_a_field_added_after_the_key_was_written_is_not_graded_against_it() -> None:
    answer = {"applicant_name": {"value": "Zyvq Imports Ltd (synthetic)"}}

    old_key = [g.field for g in grade_pack(answer, {"tax_id": ABSENT})]
    new_key = grade_pack(answer, {"applicant_name": {"value": "Zyvq Imports Ltd"}})

    assert "applicant_name" not in old_key, "a key that never asked can't call it invented"
    assert "incoterm" in old_key, "any other field a key leaves out still counts as absent"
    assert new_key[0].outcome is Outcome.CORRECT, "a key that states it grades it"


def test_an_answer_with_one_wrong_field_scores_one_wrong() -> None:
    fields = json.loads(ANSWER_KEYS[0].read_text(encoding="utf-8"))["fields"]
    extracted = {name: perfect(entry, name) for name, entry in fields.items()}
    extracted["invoice_total"] = money("1.00", fields["invoice_total"]["currency"])
    grades = grade_pack(extracted, fields)
    assert [(g.field, g.outcome) for g in grades if g.outcome != Outcome.CORRECT] == [
        ("invoice_total", Outcome.WRONG)
    ], "one changed field is one wrong grade, and nothing else moves"
    (total,) = (g for g in grades if g.field == "invoice_total")
    assert (total.group, total.document, total.got) == (
        "hard_stop",
        "proforma_invoice.pdf",
        f"{fields['invoice_total']['currency']} 1.00",
    ), "a grade carries what the failure list prints"


def test_at_least_thirty_answer_keys_are_committed() -> None:
    assert len(ANSWER_KEYS) >= 30, "the all-correct check above ran over every brief 05 pack"
