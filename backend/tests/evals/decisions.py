"""Is the decision any good? Two questions, one command each.

`book`: does the score separate the loans that were repaid from the ones that weren't? It scores
the 1,500 invented companies of dataset v3. Their outcomes follow a rule we wrote, so this says how
much of that rule the scorecard recovers and nothing about real borrowers.

`agreement`: does the application get the same answer from what the model read as from the true
facts? It reads the records that `tests.evals.run --save-records` wrote.

Run from backend/:
    uv run python -m tests.evals.decisions book
    uv run python -m tests.evals.decisions agreement ../runs/<run folder>
"""

import argparse
import json
import random
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import date
from pathlib import Path
from typing import Any

from app.adapters.policy_file import load_policy
from app.domain.extraction import ExtractedApplication
from app.domain.facts import CreditFacts, Money, facts_from
from app.domain.score import Outcome, ScoreResult
from app.domain.scorecard import ReferenceData, score
from app.services.extract import PASSING
from synthetic.v3 import loan as book_shapes
from synthetic.v3.book import BOOK_SEED, BOOK_SIZE, Application, draw
from synthetic.v3.measure import auc
from tests.evals.answer_key import to_extracted

SCORED_ON = date(2026, 12, 22)  # for packs: fixed, so a rerun on another day gives the same table
RESAMPLES = 400


@dataclass(frozen=True)
class Scored:
    result: ScoreResult
    defaulted: bool


def _plain(value: Any) -> Any:
    if isinstance(value, book_shapes.Money):
        return Money(value.amount, value.currency)
    return tuple(map(_plain, value)) if isinstance(value, tuple) else value


def credit_facts(facts: book_shapes.Facts) -> CreditFacts:
    """The generator can't import the app, so it has its own copy of these names."""
    return CreditFacts(**{f.name: _plain(getattr(facts, f.name)) for f in fields(CreditFacts)})


def score_book(book: Sequence[Application], reference: ReferenceData) -> list[Scored]:
    return [
        Scored(
            score(f"book-{i}", credit_facts(app.loan.facts), reference, app.loan.applied_on),
            app.defaulted,
        )
        for i, app in enumerate(book)
    ]


def separation(rows: Sequence[Scored]) -> float:
    """The chance that a loan that failed scored below one that was repaid. 0.5 is a coin toss."""
    return auc([-row.result.score for row in rows], [row.defaulted for row in rows])


def _interval(rows: Sequence[Scored]) -> tuple[float, float]:
    rng = random.Random(0)  # noqa: S311 - reproducible resampling, not security
    draws = sorted(separation(rng.choices(rows, k=len(rows))) for _ in range(RESAMPLES))
    return draws[round(0.025 * (RESAMPLES - 1))], draws[round(0.975 * (RESAMPLES - 1))]


def _rate(rows: Sequence[Scored]) -> str:
    failed = sum(row.defaulted for row in rows)
    return f"{failed / len(rows):.1%} ({failed} of {len(rows)})" if rows else "none"


def book_report(rows: Sequence[Scored]) -> str:
    low, high = _interval(rows)
    lines = [
        f"{len(rows)} invented applications. {_rate(rows)} defaulted.",
        f"The score separates them {separation(rows):.3f} (95% CI {low:.3f} to {high:.3f}).",
        "",
        "| Outcome | Applications | Defaulted |",
        "|---|---|---|",
    ]
    for outcome in Outcome:
        group = [row for row in rows if row.result.outcome is outcome]
        lines.append(f"| {outcome} | {len(group) / len(rows):.1%} | {_rate(group)} |")
    lines += ["", "| Score | Applications | Defaulted |", "|---|---|---|"]
    for start in range(0, 100, 10):
        end = 101 if start == 90 else start + 10
        group = [row for row in rows if start <= row.result.score < end]
        lines.append(f"| {start} to {end - 1} | {len(group)} | {_rate(group)} |")
    return "\n".join(lines)


def agreement_report(records: Path, reference: ReferenceData) -> str:
    """One row per run of a pack: the answer from the true facts, and what the app does with the
    extracted ones. A pack stopped for review hasn't been decided, so it can't disagree."""
    rows: list[str] = []
    counts: Counter[str] = Counter()
    for path in sorted(records.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if "error" in record:
            counts["failed to extract"] += 1
            continue
        truth, read = (
            score(record["pack"], facts_from(extracted), reference, SCORED_ON)
            for extracted in (
                to_extracted(record["answer_key"]),
                ExtractedApplication.model_validate(record["extracted"]),
            )
        )
        stopped = any(check["verdict"] not in PASSING for check in record["checks"])
        same = "same" if truth.outcome is read.outcome else "different"
        kind = f"sent to a person, would be {same}" if stopped else f"decided, {same}"
        counts[kind] += 1
        rows.append(f"| {path.stem} | {truth.outcome} {truth.score} | "
                    f"{read.outcome} {read.score} | {kind} |")  # fmt: skip
    head = ["| Pack | True facts | Facts as read | What happens |", "|---|---|---|---|"]
    return "\n".join([*(f"{n} {kind}" for kind, n in counts.most_common()), "", *head, *rows])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.evals.decisions")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("book", help="score the 1,500 invented companies")
    agreement = commands.add_parser("agreement", help="extracted facts against true facts")
    agreement.add_argument("records", type=Path)
    args = parser.parse_args(argv)
    _, reference = load_policy()
    if args.command == "book":
        print(book_report(score_book(list(draw(BOOK_SEED, BOOK_SIZE)), reference)))
    else:
        print(agreement_report(args.records, reference))
    return 0


if __name__ == "__main__":
    sys.exit(main())
