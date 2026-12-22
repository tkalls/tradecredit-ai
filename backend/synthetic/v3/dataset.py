"""Write dataset v3 to disk. The seeds are fixed, so every run gives the same bytes."""

import hashlib
import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from synthetic.v3.book import (
    BOOK_SEED,
    BOOK_SIZE,
    START,
    TZS_PER_USD,
    Application,
    chance,
    draw,
    outcome_rule,
)
from synthetic.v3.demo import write_demo_packs
from synthetic.v3.loan import Fact, Money
from synthetic.v3.measure import measure
from synthetic.v3.splits import SPLITS, write_split


def _plain(value: Fact) -> object:
    if isinstance(value, Money):
        return {"amount": str(value.amount), "currency": value.currency}
    if isinstance(value, tuple):
        return [_plain(month) for month in value]
    return value.isoformat() if isinstance(value, date) else value


def book_files(book: Sequence[Application]) -> dict[str, bytes]:
    """The facts and the outcomes, apart, so nothing that scores can read an outcome by accident."""
    facts, outcomes = [], []
    for item in book:
        loan = item.loan
        facts.append(
            {
                "application_id": loan.id,
                "applied_on": loan.applied_on.isoformat(),
                **{name: _plain(value) for name, value in loan.facts.items()},
            }
        )
        parts = {name: round(part, 4) for name, part in item.parts.items()}
        outcomes.append(
            {
                "application_id": loan.id,
                "defaulted": item.defaulted,
                "chance": round(chance(item.parts), 4),
                "parts": {"start": START, **parts},
                "lowest_month_end_balance": str(min(loan.closing_balances)),
            }
        )
    return {
        name: "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows).encode()
        for name, rows in (("applications.jsonl", facts), ("outcomes.jsonl", outcomes))
    }


def write_book(out: Path) -> dict[str, object]:
    """Write applications.jsonl and outcomes.jsonl, and return what dataset.json says of them."""
    book = list(draw(BOOK_SEED, BOOK_SIZE))
    files = book_files(book)
    out.mkdir(parents=True, exist_ok=True)
    for name in files:
        if (out / name).exists():
            raise FileExistsError(f"Refusing to overwrite {out / name}")
    for name, content in files.items():
        (out / name).write_bytes(content)
    return {
        "note": "Invented companies. The outcomes follow the rule below, which we wrote, so they "
        "can test a scorecard and say nothing about real borrowers.",
        "schema_version": "2",
        "seed": BOOK_SEED,
        "applications": len(book),
        "tzs_per_usd": TZS_PER_USD,
        "outcome_rule": outcome_rule(),
        **measure(book),
        "files": {
            name: {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            for name, content in files.items()
        },
    }


def write_dataset(out: Path) -> None:
    """Everything: the book, dataset.json and the packs."""
    summary = write_book(out)
    (out / "dataset.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    write_demo_packs(out / "packs" / "demo")
    for split in SPLITS:
        write_split(split, out / "packs" / split)
