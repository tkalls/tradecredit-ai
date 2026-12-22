"""Loads the credit policy, the sanctions list and the rate sheet from their folder.

Everything is checked here, once, at start-up: a policy that can't be read must stop the app, not
an application halfway through scoring.
"""

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.domain.policy import Clause, Policy
from app.domain.scorecard import ReferenceData

POLICY_FOLDER = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "policy"
_HEADING = re.compile(r"### (\d+\.\d+) (\S.*)")


class BadPolicy(ValueError):
    """A policy file that can't be used as it stands."""


def load_policy(folder: Path = POLICY_FOLDER) -> tuple[Policy, ReferenceData]:
    """The clauses, and the lists the scorecard looks things up in. Raises BadPolicy."""
    clauses = _clauses((folder / "credit-policy.md").read_text(encoding="utf-8"))
    sanctioned = _names((folder / "sanctions.txt").read_text(encoding="utf-8"))
    rates = _rates((folder / "rates.json").read_text(encoding="utf-8"))
    return clauses, ReferenceData(sanctioned, rates)


def _clauses(text: str) -> Policy:
    clauses: dict[str, Clause] = {}
    for section in re.split(r"^(?=#)", text, flags=re.MULTILINE):
        if not section.startswith("###"):
            continue
        heading, _, body = section.partition("\n")
        match = _HEADING.fullmatch(heading.strip())
        paragraphs = [" ".join(paragraph.split()) for paragraph in body.strip().split("\n\n")]
        if match is None or not any(paragraphs):
            raise BadPolicy(f"can't read a clause under {heading!r}")
        if match[1] in clauses:
            raise BadPolicy(f"clause {match[1]} is used twice")
        clauses[match[1]] = Clause(match[1], match[2], "\n\n".join(paragraphs))
    if not clauses:
        raise BadPolicy("the policy has no clauses")
    return clauses


def _names(text: str) -> frozenset[str]:
    lines = [line.strip() for line in text.splitlines()]
    names = frozenset(line for line in lines if line and not line.startswith("#"))
    if not names:
        raise BadPolicy("the sanctions list has no names, so it would stop nobody")
    return names


def _rates(text: str) -> dict[str, Decimal]:
    rates: dict[str, Decimal] = {}
    for currency, units in json.loads(text, parse_float=Decimal)["units_per_usd"].items():
        try:
            rate = Decimal(units)
        except InvalidOperation as error:
            raise BadPolicy(f"the {currency} rate {units!r} isn't a number") from error
        if not rate.is_finite() or rate <= 0:
            raise BadPolicy(f"the {currency} rate must be above zero, not {units}")
        rates[currency] = rate
    if rates.get("USD") != 1:
        raise BadPolicy("rates are units per USD, so USD must be 1")
    return rates
