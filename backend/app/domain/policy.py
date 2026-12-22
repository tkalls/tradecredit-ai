"""The credit policy as numbered clauses, so every reason can point at the rule behind it."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Clause:
    id: str  # "2.3"
    title: str
    text: str


type Policy = Mapping[str, Clause]  # by clause id
