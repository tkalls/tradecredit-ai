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


def test_local_llm_settings_default_to_ollama_and_qwen3_sampling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ("TC_LLM_PROVIDER", "TC_LOCAL_URL", "TC_LOCAL_MODEL", "TC_LOCAL_TOP_P"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("TC_LOCAL_TEMPERATURE", "")

    settings = Settings.from_env()

    assert settings.llm_provider == "anthropic"
    assert (settings.local_url, settings.local_model) == ("http://localhost:11434/v1", "qwen3:4b")
    assert settings.local_sampling == {"temperature": 0.7, "top_p": 0.8}


def test_local_llm_settings_are_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TC_LLM_PROVIDER", "local")
    monkeypatch.setenv("TC_LOCAL_URL", "http://localhost:8080/v1")
    monkeypatch.setenv("TC_LOCAL_MODEL", "qwen3-8b")
    monkeypatch.setenv("TC_LOCAL_TEMPERATURE", "0.2")
    monkeypatch.setenv("TC_LOCAL_TOP_P", "0.95")

    settings = Settings.from_env()

    assert (settings.llm_provider, settings.local_url, settings.local_model) == (
        "local",
        "http://localhost:8080/v1",
        "qwen3-8b",
    )
    assert settings.local_sampling == {"temperature": 0.2, "top_p": 0.95}


def test_the_database_url_is_read_and_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TC_DATABASE_URL", "postgresql://tc:not-a-real-password@db/tc")

    settings = Settings.from_env()

    assert settings.database_url == "postgresql://tc:not-a-real-password@db/tc"
    assert "not-a-real-password" not in repr(settings), "the URL holds the password"
