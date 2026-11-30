"""Settings read from the environment. Copy .env.example to .env and fill it in."""

import os
from dataclasses import dataclass, field
from typing import Self

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"


@dataclass(frozen=True, slots=True)
class Settings:
    # repr=False keeps the key out of logs and tracebacks.
    anthropic_api_key: str = field(repr=False)
    model: str
    effort: str

    @classmethod
    def from_env(cls) -> Self:
        """Read the settings; an unset or empty TC_MODEL / TC_EFFORT falls back to the default."""
        return cls(
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            model=os.environ.get("TC_MODEL") or DEFAULT_MODEL,
            effort=os.environ.get("TC_EFFORT") or DEFAULT_EFFORT,
        )
