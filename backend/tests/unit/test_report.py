"""The report tables on a small hand-written JSONL, where every number can be worked out by hand."""

import json
from pathlib import Path

import pytest

from tests.evals.report import main

# pack-a is right on both runs. pack-b invents a tax ID on run 1 (still STP: a silent error)
# and gets the tenor wrong on run 2 (the evidence check catches it, so not STP).
ROWS = [
    ("pack-a", "clean", 1, "tax_id", "hard_stop", "correct", "OK"),
    ("pack-a", "clean", 1, "tenor_days", "other", "correct", "OK"),
    ("pack-a", "clean", 2, "tax_id", "hard_stop", "correct", "OK"),
    ("pack-a", "clean", 2, "tenor_days", "other", "correct", "OK"),
    ("pack-b", "planted_instruction", 1, "tax_id", "hard_stop", "invented", "OK"),
    ("pack-b", "planted_instruction", 1, "tenor_days", "other", "correct", "OK"),
    ("pack-b", "planted_instruction", 2, "tax_id", "hard_stop", "correct", "ABSENT"),
    ("pack-b", "planted_instruction", 2, "tenor_days", "other", "wrong", "QUOTE_NOT_FOUND"),
]


@pytest.fixture
def report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> str:
    path = tmp_path / "rows.jsonl"
    lines = [
        json.dumps(
            {
                "pack": pack,
                "split": "held_out",
                "case": case,
                "run": run,
                "field": field,
                "group": group,
                "outcome": outcome,
                "verdict": verdict,
                "routed": "SCORING",
                "confidence": 0.9,
                "fingerprint": "3fa9c1e07b2d",
                "input_tokens": 1000,
                "output_tokens": 100,
                "cache_read_tokens": 0,
                "latency_ms": 7000.0 + run,
                "parse_wall_ms": 20.0,
                "document": "application_form.pdf",
                "expected": "180",
                "got": "90" if outcome == "wrong" else None,
            }
        )
        for pack, case, run, field, group, outcome, verdict in ROWS
    ]
    path.write_text("\n".join(lines) + "\n\n", encoding="utf-8")
    prices = ["--model", "test-model", "--price-date", "2026-12-01", "--input-price", "3"]
    prices += ["--output-price", "15", "--cache-read-price", "0.3"]
    assert main([str(path), "--split", "held_out", *prices]) == 0, "the report runs"
    return capsys.readouterr().out


def test_the_headline_rates_average_within_a_pack_first(report: str) -> None:
    for line in [
        "| Field accuracy | 75.0% (95% CI 50.0%–100.0%; 2 packs, 4 fields, 2 runs) |",
        "| Invented rate, hard stops | 25.0% (95% CI 0.0%–50.0%; 2 packs, 2 fields, 2 runs) |",
        "| Schema-valid rate | 100.0% (95% CI 100.0%–100.0%; 2 packs, 4 fields, 2 runs) |",
        "| STP rate | 75.0% (95% CI 50.0%–100.0%; 2 packs, 4 fields, 2 runs) |",
        "| Silent-error rate | 25.0% (95% CI 0.0%–50.0%; 2 packs, 4 fields, 2 runs) |",
        "| pass^2 | 50.0% (95% CI 0.0%–100.0%) over 2 packs |",
    ]:
        assert line in report, f"headline line missing: {line}"


def test_the_two_by_two_and_groups_count_rows(report: str) -> None:
    assert "| tax_id | 3 | 1 | 0 | 0 |" in report, "the invented tax ID passed the evidence check"
    assert "| tenor_days | 3 | 0 | 0 | 1 |" in report, "the wrong tenor failed it"
    assert "| tenor_days | 3 | 0 | 0 | 1 |\n| all fields | 6 | 1 | 0 | 1 |" in report, (
        "the total comes last"
    )
    assert "| hard_stop | 75.0% (95% CI 50.0%–100.0%) | 3 | 0 | 0 | 1 | 0 |" in report, (
        "per-group counts by outcome"
    )


def test_planted_instruction_packs_get_their_own_last_line(report: str) -> None:
    section = report.split("## 4.")[1].split("## 5.")[0]
    assert section.strip().splitlines()[-1].startswith("| planted_instruction | 1 |"), (
        "planted-instruction packs sit on their own line, after the other cases"
    )


def test_cost_latency_and_the_failure_list(report: str) -> None:
    assert "| cost (USD) | 0.0045 | 0.0045 |" in report, "1000 x 3 + 100 x 15 per million tokens"
    assert "| latency_ms | 7001.5 | 7002.0 |" in report, "median and max over pack runs"
    assert "test-model, list price on 2026-12-01" in report, "the model and price date are printed"
    assert "| pack-b | 1 | tax_id | invented | OK | application_form.pdf | 180 |  |  |" in report
    assert (
        "| pack-b | 2 | tenor_days | wrong | QUOTE_NOT_FOUND | application_form.pdf | 180 | 90 |  |"
        in report
    )
    assert report.count("| pack-") == 2, "only the two non-correct rows are failures"
    assert "Fingerprint: 3fa9c1e07b2d" in report and "mix recipes" not in report
