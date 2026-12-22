"""The written policy, its lists, and the proof that the scorecard applies what the policy says."""

import json
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest

from app.adapters.policy_file import POLICY_FOLDER, BadPolicy, load_policy
from app.domain.facts import CreditFacts
from app.domain.scorecard import (
    DECLINE_BELOW,
    FACTORS,
    FUND_FROM,
    HARD_STOPS,
    MIN_MONTHS,
    NEEDED,
    FactorRule,
    score,
)
from tests.unit.test_scorecard import STRONG, TODAY, scored, usd

POLICY, REFERENCE = load_policy()
SYNTHETIC_COUNTRIES = Path(__file__).parents[2] / "synthetic" / "sanctions.txt"
# "1.25 or more earns 18", "50% or more earns 14", "3 years or more earns 10", "100% earns 10"
BAND = re.compile(r"(\d+(?:\.\d+)?)(%?)(?: years?)?(?: or more)? earns (\d+)")


@pytest.mark.parametrize("rule", FACTORS, ids=lambda rule: rule.name)
def test_the_policy_and_the_code_give_the_same_points(rule: FactorRule) -> None:
    written = {
        Decimal(number) / (100 if percent else 1): int(points)
        for number, percent, points in BAND.findall(POLICY[rule.clause].text)
    }

    assert written == {Decimal(least): points for least, points in rule.bands.items()}


def test_the_policy_and_the_code_draw_the_bands_in_the_same_place() -> None:
    assert f"A score of {FUND_FROM} or more is funded" in POLICY["4.1"].text
    assert f"A score from {DECLINE_BELOW} up to the Fund line" in POLICY["4.2"].text
    assert f"A score below {DECLINE_BELOW} is declined" in POLICY["4.3"].text
    assert f"at least {MIN_MONTHS} months of bank inflows" in POLICY["3.7"].text


def test_every_fact_the_code_needs_is_named_in_the_policy() -> None:
    assert [label for label in NEEDED.values() if label not in POLICY["3.7"].text] == []


def test_every_clause_the_scorecard_cites_is_in_the_policy() -> None:
    everything_wrong = scored(
        tax_id=None,
        supplier_country="Qzarvia-9",
        invoice_total=usd("1"),
        operating_income=usd("1"),
    )

    cited = [stop.clause for stop in everything_wrong.hard_stops]
    assert len(cited) == len(HARD_STOPS), "every hard stop fired, so every clause is checked"
    cited += [factor.clause for factor in everything_wrong.factors]
    assert [clause for clause in cited if clause not in POLICY] == []
    assert len(set(cited)) == len(cited), "no two rules lean on the same clause"


def test_the_real_lists_work_with_the_scorecard() -> None:
    assert score("app-1", STRONG, REFERENCE, TODAY).score == 100
    assert score("app-1", CreditFacts(), REFERENCE, TODAY).score == 0


def test_the_list_has_every_country_the_test_packs_use() -> None:
    lines = SYNTHETIC_COUNTRIES.read_text(encoding="utf-8").splitlines()

    countries = {line.strip() for line in lines if line.strip() and not line.startswith("#")}
    assert countries and countries <= REFERENCE.sanctioned


def test_a_clause_reads_as_paragraphs_without_the_line_breaks() -> None:
    clause = POLICY["1.3"]

    assert (clause.id, clause.title) == ("1.3", "Who may decide")
    assert clause.text.startswith("The scorecard proposes Fund, Refer or Decline")
    assert clause.text.count("\n\n") == 1 and "\n" not in clause.text.replace("\n\n", "")
    assert "## 2" not in POLICY["1.4"].text, "a section heading ends the clause above it"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for source in POLICY_FOLDER.iterdir():
        (tmp_path / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def rates(**changes: object) -> Callable[[str], str]:
    def change(text: str) -> str:
        sheet = json.loads(text)
        sheet["units_per_usd"].update(changes)
        return json.dumps(sheet)

    return change


def test_a_rate_written_without_quotes_is_still_exact(folder: Path) -> None:
    path = folder / "rates.json"
    path.write_text(rates(EUR=0.9)(path.read_text(encoding="utf-8")), encoding="utf-8")

    assert load_policy(folder)[1].rates["EUR"] == Decimal("0.9"), "not 0.90000000000000002"


@pytest.mark.parametrize(
    ("file", "change", "message"),
    [
        ("credit-policy.md", lambda text: text + "\n### 2.3 Again\nTwice.\n", "2.3 is used twice"),
        ("credit-policy.md", lambda text: text + "\n### 6.1 Empty\n", "6.1 Empty"),
        ("credit-policy.md", lambda text: text + "\n### Six Typo\nLost.\n", "Six Typo"),
        ("credit-policy.md", lambda text: "", "no clauses"),
        ("sanctions.txt", lambda text: "# nothing listed\n\n", "no names"),
        ("rates.json", rates(TZS="0"), "TZS"),
        ("rates.json", rates(TZS="-2500"), "TZS"),
        ("rates.json", rates(TZS="NaN"), "TZS"),
        ("rates.json", rates(TZS="lots"), "TZS"),
        ("rates.json", rates(USD="2"), "USD"),
    ],
)
def test_a_broken_policy_file_stops_the_start_up(
    folder: Path, file: str, change: Callable[[str], str], message: str
) -> None:
    load_policy(folder)
    path = folder / file
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")

    with pytest.raises(BadPolicy, match=message):
        load_policy(folder)
