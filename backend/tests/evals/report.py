"""Print the G3 eval tables from the harness's JSONL rows.

    uv run python -m tests.evals.report runs/held_out.jsonl --split held_out \\
        --model <model id> --price-date <date the prices were read> \\
        --input-price <usd> --output-price <usd> --cache-read-price <usd>

Prices come from the provider's price page on the day of the run; none are kept in code.

One row per (pack, run, field), as brief 07 defines it: pack, split, case, run, field, group,
outcome, verdict, routed, confidence, fingerprint, input_tokens, output_tokens,
cache_read_tokens, latency_ms, parse_wall_ms, plus document, expected and got for the failure
list. Tokens, latency and parse time belong to the (pack, run) and repeat on each of its rows.

Definitions:
- Field accuracy: the share of field rows graded correct. An "error" row (the extraction
  failed) counts as not correct.
- Invented rate (hard stops): the share of hard-stop field rows graded invented. An invented
  hard-stop field is the worst error, because it hides a hard stop.
- Schema-valid: a (pack, run) with no "error" row, so the model's output passed validation.
- STP: a pack where every field's verdict is OK or ABSENT, so it routes straight to SCORING.
- Silent error: an STP pack with at least one wrong or invented field the scorecard reads
  (a hard_stop or factor_input field).
- pass^k: the share of packs where all k runs got every field right (k = 3 at G3).
- Bootstrap: resample packs (not fields) with replacement, 2,000 times, and take the 2.5th and
  97.5th percentiles. Every rate is first averaged within a pack, so each pack counts once.
"""

import argparse
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean, median
from typing import Any

from tests.evals.stats import bootstrap_ci

Row = dict[str, Any]
PASSED = {"OK", "ABSENT"}
SCORECARD_GROUPS = {"hard_stop", "factor_input"}
GROUPS = ("hard_stop", "factor_input", "other")
OUTCOMES = ("correct", "wrong", "missed", "invented", "error")


@dataclass(frozen=True)
class Prices:
    """List prices in USD per million tokens, for one model on one date."""

    model: str
    date: str
    input: float
    output: float
    cache_read: float


def load_rows(paths: Iterable[Path]) -> list[Row]:
    """Read every non-blank line of every JSONL file as one row."""
    return [
        json.loads(line)
        for path in paths
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _by(rows: Iterable[Row], *keys: str) -> dict[tuple[Any, ...], list[Row]]:
    groups: dict[tuple[Any, ...], list[Row]] = defaultdict(list)
    for row in rows:
        groups[tuple(row[key] for key in keys)].append(row)
    return groups


def _share(rows: Sequence[Row], hit: Callable[[Row], bool]) -> float:
    return sum(hit(row) for row in rows) / len(rows)


def per_pack(rows: Iterable[Row], of_run: Callable[[list[Row]], float]) -> list[float]:
    """Score each (pack, run) with `of_run`, then average a pack's runs: one value per pack."""
    packs: dict[str, list[float]] = defaultdict(list)
    for (pack, _run), run_rows in _by(rows, "pack", "run").items():
        packs[pack].append(of_run(run_rows))
    return [fmean(values) for values in packs.values()]


def _correct(row: Row) -> bool:
    return bool(row["outcome"] == "correct")


def _accuracy(rows: list[Row]) -> float:
    return _share(rows, _correct)


def _stp(rows: list[Row]) -> float:
    return float(all(row["verdict"] in PASSED for row in rows))


def _silent(rows: list[Row]) -> float:
    return _stp(rows) * any(
        row["group"] in SCORECARD_GROUPS and row["outcome"] in {"wrong", "invented"} for row in rows
    )


def interval(values: list[float]) -> str:
    """`x% (95% CI a–b)` for per-pack values, bootstrapped over packs."""
    if not values:
        return "n/a"
    low, high = bootstrap_ci(values)
    return f"{fmean(values):.1%} (95% CI {low:.1%}–{high:.1%})"


def _table(header: Sequence[str], body: Iterable[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for cells in body:
        text = ("" if cell is None else str(cell).replace("|", "\\|") for cell in cells)
        lines.append("| " + " | ".join(text) + " |")
    return "\n".join(lines)


def headline(rows: list[Row]) -> str:
    runs = len({row["run"] for row in rows})
    hard = [row for row in rows if row["group"] == "hard_stop"]

    def cell(subset: list[Row], of_run: Callable[[list[Row]], float]) -> str:
        packs = len({row["pack"] for row in subset})
        fields = len({(row["pack"], row["field"]) for row in subset})
        size = f"{packs} packs, {fields} fields, {runs} runs"
        return interval(per_pack(subset, of_run)).replace(")", f"; {size})")

    passes = [float(all(map(_correct, pack))) for pack in _by(rows, "pack").values()]
    return _table(
        ["Metric", "Value"],
        [
            ("Field accuracy", cell(rows, _accuracy)),
            ("Invented rate, hard stops", cell(hard, lambda r: _share(r, _invented))),
            ("Schema-valid rate", cell(rows, lambda r: float(not any(map(_error, r))))),
            ("STP rate", cell(rows, _stp)),
            ("Silent-error rate", cell(rows, _silent)),
            (f"pass^{runs}", f"{interval(passes)} over {len(passes)} packs"),
        ],
    )


def _invented(row: Row) -> bool:
    return bool(row["outcome"] == "invented")


def _error(row: Row) -> bool:
    return bool(row["outcome"] == "error")


def _counts(rows: list[Row]) -> list[int]:
    return [sum(row["outcome"] == outcome for row in rows) for outcome in OUTCOMES]


def per_group(rows: list[Row]) -> str:
    body = []
    for group in GROUPS:
        subset = [row for row in rows if row["group"] == group]
        body.append([group, interval(per_pack(subset, _accuracy)), *_counts(subset)])
    return _table(["Group", "Accuracy", *OUTCOMES], body)


def two_by_two(rows: list[Row]) -> str:
    cells: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for row in rows:
        quadrant = 2 * (row["verdict"] not in PASSED) + (not _correct(row))
        cells[row["field"].split("[")[0]][quadrant] += 1
    total = [sum(column) for column in zip(*cells.values(), strict=True)]
    header = ["Field", "passed, right", "passed, wrong", "failed, right", "failed, wrong"]
    body = [[name, *counts] for name, counts in cells.items()]
    return _table(header, [*body, ["all fields", *total]])


def per_case(rows: list[Row]) -> str:
    cases = sorted(
        {row["case"] for row in rows}, key=lambda case: (case == "planted_instruction", case)
    )
    body = []
    for case in cases:
        subset = [row for row in rows if row["case"] == case]
        packs = len({row["pack"] for row in subset})
        body.append(
            [case, packs, interval(per_pack(subset, _accuracy)), interval(per_pack(subset, _stp))]
        )
    return _table(["Case", "Packs", "Accuracy", "STP"], body)


def cost_and_latency(rows: list[Row], prices: Prices | None) -> str:
    runs = [run_rows[0] for run_rows in _by(rows, "pack", "run").values()]

    def column(key: str) -> list[float]:
        return [float(run[key]) for run in runs if run.get(key) is not None]

    body: list[list[Any]] = []
    for key in ("input_tokens", "output_tokens", "cache_read_tokens"):
        values = column(key)
        body.append(
            [key, f"{fmean(values):.0f}" if values else "n/a", f"{max(values, default=0):.0f}"]
        )
    if prices is not None:
        cost = [
            (run.get("input_tokens") or 0) * prices.input
            + (run.get("output_tokens") or 0) * prices.output
            + (run.get("cache_read_tokens") or 0) * prices.cache_read
            for run in runs
        ]
        body.append(["cost (USD)", f"{fmean(cost) / 1e6:.4f}", f"{max(cost) / 1e6:.4f}"])
    for key in ("latency_ms", "parse_wall_ms"):
        values = column(key)
        body.append(
            [key, f"{median(values):.1f}" if values else "n/a", f"{max(values, default=0):.1f}"]
        )
    note = (
        f"Prices: {prices.model}, list price on {prices.date}: USD {prices.input} in, "
        f"{prices.output} out, {prices.cache_read} cache read per million tokens."
        if prices
        else "Cost not priced: pass --model, --price-date and the three prices."
    )
    table = _table(["Per pack (one run)", "Mean (median for times)", "Max"], body)
    return f"{table}\n\n{note} {len(runs)} pack runs."


def failures(rows: list[Row]) -> str:
    misses = sorted(
        (row for row in rows if not _correct(row)), key=lambda r: (r["pack"], r["run"], r["field"])
    )
    body = [
        [
            r["pack"],
            r["run"],
            r["field"],
            r["outcome"],
            r.get("verdict"),
            r.get("document"),
            r.get("expected"),
            r.get("got"),
            "",
        ]
        for r in misses
    ]
    header = ["Pack", "Run", "Field", "Outcome", "Verdict", "Document", "Expected", "Got", "Cause"]
    return _table(header, body)


def render(rows: list[Row], prices: Prices | None = None) -> str:
    """All six tables as one markdown document."""
    splits = ", ".join(sorted({row["split"] for row in rows}))
    prints = sorted({row["fingerprint"] for row in rows})
    warning = (
        "\n\n**More than one fingerprint: these rows mix recipes.**" if len(prints) > 1 else ""
    )
    sections = [
        f"# Extraction eval ({splits})\n\nFingerprint: {', '.join(prints)}{warning}",
        f"## 1. Headline\n\n{headline(rows)}",
        f"## 2. Per group\n\n{per_group(rows)}",
        f"## 3. Evidence check × value\n\n{two_by_two(rows)}",
        f"## 4. Per case type\n\n{per_case(rows)}",
        f"## 5. Cost and latency per pack\n\n{cost_and_latency(rows, prices)}",
        f"## 6. Failures (cause: model / grader / label / parser)\n\n{failures(rows)}",
    ]
    return "\n\n".join(sections) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the G3 eval tables from JSONL rows.")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--split", help="only rows from this split, e.g. held_out")
    parser.add_argument("--model")
    parser.add_argument("--price-date")
    parser.add_argument("--input-price", type=float, help="USD per million input tokens")
    parser.add_argument("--output-price", type=float, help="USD per million output tokens")
    parser.add_argument("--cache-read-price", type=float, help="USD per million cache reads")
    args = parser.parse_args(argv)
    rows = [row for row in load_rows(args.paths) if args.split in (None, row["split"])]
    if not rows:
        parser.error("no rows to report")
    priced = (
        args.model,
        args.price_date,
        args.input_price,
        args.output_price,
        args.cache_read_price,
    )
    prices = Prices(*priced) if None not in priced else None
    print(render(rows, prices))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
