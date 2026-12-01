"""Turn a brief 05 answer key into the ExtractedApplication a perfect model would return.

The unit tests and `run.py --provider fake` both answer with it, so a dry run proves the
harness and grader can reach 100% before any model is paid for.
"""

from collections.abc import Mapping
from typing import Any, get_origin

from app.domain.extraction import ExtractedApplication
from tests.evals.grade import ABSENT, FIELDS


def _entry(name: str, entry: Mapping[str, Any]) -> dict[str, Any]:
    evidence = (
        {key: entry[key] for key in ("document", "page", "quote")} if "document" in entry else None
    )
    if FIELDS[name][0] == "money":
        value = {"amount": entry.get("amount"), "currency": entry.get("currency")}
    else:
        value = {"value": entry.get("value")}
    return {**value, "confidence": 1.0, "evidence": evidence}


def _field(name: str, entry: Any) -> Any:
    if get_origin(ExtractedApplication.model_fields[name].annotation) is not list:
        return _entry(name, entry)
    # A list field the pack doesn't contain is {"value": null} in the key.
    return [_entry(name, item) for item in entry] if isinstance(entry, list) else []


def to_extracted(fields: Mapping[str, Any]) -> ExtractedApplication:
    """The schema object for an answer key's `fields`; Pydantic validates every value."""
    return ExtractedApplication.model_validate(
        {name: _field(name, fields.get(name, ABSENT)) for name in FIELDS}
    )
