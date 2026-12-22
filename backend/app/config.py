"""Settings read from the environment. Copy .env.example to .env and fill it in."""

import os
from dataclasses import dataclass, field
from typing import Self

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
DEFAULT_LLM_PROVIDER = "anthropic"
DEFAULT_LOCAL_URL = "http://localhost:11434/v1"
DEFAULT_LOCAL_MODEL = "qwen3:4b"
# Qwen3's recommended sampling for non-thinking mode.
DEFAULT_LOCAL_TEMPERATURE = 0.7
DEFAULT_LOCAL_TOP_P = 0.8


@dataclass(frozen=True, slots=True)
class Settings:
    # repr=False keeps the key out of logs and tracebacks.
    anthropic_api_key: str = field(repr=False)
    model: str
    effort: str
    llm_provider: str = DEFAULT_LLM_PROVIDER
    local_url: str = DEFAULT_LOCAL_URL
    local_model: str = DEFAULT_LOCAL_MODEL
    local_temperature: float = DEFAULT_LOCAL_TEMPERATURE
    local_top_p: float = DEFAULT_LOCAL_TOP_P
    # Empty means in memory. repr=False because the URL holds the password.
    database_url: str = field(default="", repr=False)

    @property
    def local_sampling(self) -> dict[str, float]:
        return {"temperature": self.local_temperature, "top_p": self.local_top_p}

    @classmethod
    def from_env(cls) -> Self:
        """Read the settings; an unset or empty TC_* value falls back to its default."""
        return cls(
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            model=os.environ.get("TC_MODEL") or DEFAULT_MODEL,
            effort=os.environ.get("TC_EFFORT") or DEFAULT_EFFORT,
            llm_provider=os.environ.get("TC_LLM_PROVIDER") or DEFAULT_LLM_PROVIDER,
            local_url=os.environ.get("TC_LOCAL_URL") or DEFAULT_LOCAL_URL,
            local_model=os.environ.get("TC_LOCAL_MODEL") or DEFAULT_LOCAL_MODEL,
            local_temperature=float(
                os.environ.get("TC_LOCAL_TEMPERATURE") or DEFAULT_LOCAL_TEMPERATURE
            ),
            local_top_p=float(os.environ.get("TC_LOCAL_TOP_P") or DEFAULT_LOCAL_TOP_P),
            database_url=os.environ.get("TC_DATABASE_URL", ""),
        )
