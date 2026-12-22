"""Dataset v3's book: the finances hang together, and no single fact gives the outcome away."""

import dataclasses
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.domain.facts import CreditFacts, Money, read_correction
from synthetic.__main__ import main
from synthetic.pdf_packs import SANCTIONED
from synthetic.v3.book import (
    BOOK_SEED,
    BOOK_SIZE,
    HELD_OUT_SEED,
    RAMPS,
    START,
    Application,
    chance,
    debt_cover,
    draw,
    loan_in_months,
    low_balance,
    usd_on_tzs,
)
from synthetic.v3.dataset import book_files, write_book
from synthetic.v3.demo import DECLINE, FUND, PLANTED, REFER
from synthetic.v3.measure import auc, measure
from synthetic.v3.names import SANCTIONED_SUPPLIERS

COMMITTED = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "v3" / "dataset.json"


@pytest.fixture(scope="module")
def book() -> list[Application]:
    return list(draw(BOOK_SEED, BOOK_SIZE))


def rows(content: bytes) -> list[dict[str, Any]]:
    return [json.loads(line) for line in content.decode().splitlines()]


def credit_facts(row: dict[str, Any]) -> CreditFacts:
    """A row as the scorecard's input, each value read the way an officer's correction is."""
    facts: dict[str, Any] = {}
    for field in dataclasses.fields(CreditFacts):
        value = row[field.name]
        if field.name == "monthly_inflows":
            facts[field.name] = tuple(Money(Decimal(m["amount"]), m["currency"]) for m in value)
        elif isinstance(value, dict):
            facts[field.name] = read_correction(field.name, value["amount"], value["currency"])
        else:
            text = None if value is None else str(value)
            facts[field.name] = read_correction(field.name, text, None)
    return CreditFacts(**facts)


def test_the_same_seed_gives_the_same_bytes_however_many_are_drawn() -> None:
    small = book_files(list(draw(BOOK_SEED, 40)))
    assert small == book_files(list(draw(BOOK_SEED, 40)))
    longer = book_files(list(draw(BOOK_SEED, 60)))
    for name, content in small.items():
        assert longer[name].startswith(content), f"{name}: a longer book starts the same way"
    assert small != book_files(list(draw(BOOK_SEED + 1, 40))), "another seed, another book"


def test_the_full_book_matches_the_committed_checksums(tmp_path: Path) -> None:
    summary = json.loads(json.dumps(write_book(tmp_path)))
    assert summary == json.loads(COMMITTED.read_text(encoding="utf-8")), (
        "regenerate dataset.json with: python -m synthetic v3"
    )


def test_every_row_is_the_facts_a_scorecard_reads_and_nothing_more(
    book: list[Application],
) -> None:
    files = book_files(book)
    facts, outcomes = rows(files["applications.jsonl"]), rows(files["outcomes.jsonl"])
    assert [row["application_id"] for row in facts] == [row["application_id"] for row in outcomes]
    allowed = {"application_id", "applied_on"} | {f.name for f in dataclasses.fields(CreditFacts)}
    for row in facts:
        assert set(row) == allowed, "an outcome or a hidden part never sits beside the facts"
        read = credit_facts(row)
        assert read.registration_date is not None
        assert len(read.monthly_inflows) == 12
        assert row["applied_on"] > read.registration_date.isoformat()


def test_each_loan_hangs_together(book: list[Application]) -> None:
    names = [item.loan.facts.applicant_name for item in book]
    assert len(set(names)) == len(book) == BOOK_SIZE, "one application per company"
    for item in book:
        loan, facts = item.loan, item.loan.facts
        assert sum(line.amount for line in loan.goods) == facts.invoice_total.amount, loan.id
        assert all(line.amount > 0 for line in loan.goods), loan.id
        assert loan.month_ends[-1] < loan.applied_on, "the statement ends before the application"
        opened = loan.month_ends[0].replace(day=1)
        assert facts.registration_date <= opened, "a company exists for its 12 months of papers"
        banked = sum(month.amount for month in facts.monthly_inflows)
        assert Decimal("0.6") < banked / loan.revenue < Decimal("1.1"), "revenue drives inflows"


def test_only_the_banks_list_reads_like_the_banks_list(book: list[Application]) -> None:
    def fold(name: str) -> str:
        return "".join(char for char in name.casefold() if char.isalnum())

    assert sorted(SANCTIONED_SUPPLIERS) == [
        "Drovanqi Metals Export Co (synthetic)",
        "Pravzhen Industrial Supplies (synthetic)",
        "Xelquora Machinery Trading (synthetic)",
    ], "spelled as the credit policy spells them"
    loans = [item.loan for item in (*book, *draw(HELD_OUT_SEED, 400))]
    loans += [REFER, FUND, DECLINE, PLANTED]
    for listed, used in (
        (SANCTIONED_SUPPLIERS, {loan.facts.supplier_name for loan in loans}),
        (SANCTIONED, {loan.facts.supplier_country for loan in loans}),
    ):
        assert set(listed) <= used, "every name on the list turns up"
        folded = [fold(name) for name in listed]
        for name in used - set(listed):
            near = [entry for entry in folded if entry in fold(name) or fold(name) in entry]
            assert near == [], f"{name} could be taken for a sanctioned one"


def test_the_book_has_weak_companies_and_hard_stops_at_realistic_rates(
    book: list[Application],
) -> None:
    rates: Any = measure(book)["rates"]
    assert 0.13 <= rates["defaulted"] <= 0.17, "about 15% default"
    for weak in ("debt cover below 1", "current ratio below 1", "trading under two years"):
        assert 0.05 <= rates[weak] <= 0.3, weak
    assert 0.02 <= rates["operating loss"] <= 0.06
    for stop in ("no tax ID", "request above the invoice"):
        assert 0.02 <= rates[stop] <= 0.06, stop
    for stop in ("sanctioned supplier", "sanctioned supplier country"):
        assert 0.005 <= rates[stop] <= 0.03, stop


def test_no_single_fact_gives_the_outcome_away(book: list[Application]) -> None:
    areas: Any = measure(book)["auc"]
    alone = {**areas["each fact alone"], **areas["each ratio alone"]}
    assert max(alone.values()) < 0.75, alone
    assert 0.8 <= areas["the true chance of default"] <= 0.9, "outcomes follow the finances"
    assert areas["the most CreditFacts can show"] > max(alone.values()), "facts together beat one"
    assert areas["each ratio alone"]["loan in months of inflow"] > 0.6, "loan size matters"


def test_the_chance_of_default_follows_the_written_rule(book: list[Application]) -> None:
    safe = 0
    for item in book:
        measured = {
            "debt_cover": debt_cover(item.loan),
            "loan_size": loan_in_months(item.loan),
            "low_balance": low_balance(item.loan),
        }
        for name, (most, starts, worst) in RAMPS.items():
            along = (measured[name] - starts) / (worst - starts)
            want = 0 if along <= 0 else most if along >= 1 else most * along
            assert item.parts[name] == pytest.approx(want), f"{item.loan.id} {name}"
        assert (item.parts["currency"] > 0) == usd_on_tzs(item.loan)
        safe += chance(item.parts) == START
    assert safe > 100, "plenty of loans have nothing against them"
    assert chance({"all": 5.0}) == 0.95, "never a certainty"


def test_auc_on_loans_ranked_by_hand() -> None:
    assert auc([1, 2, 3, 4], [False, False, True, True]) == 1, "every failure ranks above"
    assert auc([4, 3, 2, 1], [False, False, True, True]) == 1, "or every failure below"
    assert auc([1, 1, 1, 1], [False, True, False, True]) == 0.5, "ties count as half"
    assert auc([1, 2, 3, 4], [False, True, False, True]) == 0.75, "3 of the 4 pairs are in order"
    with pytest.raises(ValueError, match="both"):
        auc([1, 2], [True, True])


def test_held_out_companies_share_no_name_with_the_book(book: list[Application]) -> None:
    ours = {item.loan.facts.applicant_name.split()[0] for item in book}
    theirs = {item.loan.facts.applicant_name.split()[0] for item in draw(HELD_OUT_SEED, 400)}
    assert not ours & theirs
    with pytest.raises(ValueError, match="company names"):
        list(draw(HELD_OUT_SEED, 401))


def test_the_book_command_writes_two_files_and_never_overwrites(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["v3", "--book-only", "--out", str(tmp_path)])
    written = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    assert sorted(written) == ["applications.jsonl", "outcomes.jsonl"]
    with pytest.raises(SystemExit) as error:
        main(["v3", "--book-only", "--out", str(tmp_path)])
    assert error.value.code == 2
    assert "Refusing to overwrite" in capsys.readouterr().err
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == written
