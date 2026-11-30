from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    name: str
    pages: tuple[str, ...]
    parser: str
