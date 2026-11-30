"""Settings.from_env reads the environment and falls back to defaults for empty values."""

import pytest

from app.config import DEFAULT_EFFORT, DEFAULT_MODEL, Settings


def test_empty_values_fall_back_to_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key-for-tests")
    monkeypatch.setenv("TC_MODEL", "")
    monkeypatch.delenv("TC_EFFORT", raising=False)

    settings = Settings.from_env()

    assert (settings.model, settings.effort) == (DEFAULT_MODEL, DEFAULT_EFFORT)
    assert "fake-key" not in repr(settings), "the key never shows up in a repr"


def test_set_values_win(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TC_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("TC_EFFORT", "high")

    settings = Settings.from_env()

    assert (settings.model, settings.effort) == ("claude-sonnet-5-5", "high")
