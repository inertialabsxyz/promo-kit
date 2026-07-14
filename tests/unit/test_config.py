"""Unit tests for Settings — defaults and secret masking (NFR-3, NFR-6)."""

from __future__ import annotations

import pytest

from promokit.config import Settings


def test_defaults() -> None:
    settings = Settings()
    assert settings.provider == "anthropic"
    assert settings.temperature == 0.0
    assert settings.platforms == ["instagram", "x"]


def test_default_model_accepts_a_pinned_temperature() -> None:
    # AnthropicProvider always sends `temperature` (providers/llm.py). Sonnet 5 / Opus 4.8 /
    # Fable 5 reject a non-default temperature with a 400, so the pinned model must be one that
    # accepts it (requirements §12 fixed-temperature determinism). Regression guard against a
    # default that would 400 on the first real API call.
    settings = Settings()
    assert settings.model == "claude-sonnet-4-6"
    assert settings.temperature == 0.0


def test_secret_values_are_masked_in_repr() -> None:
    settings = Settings(api_key="super-secret", anthropic_api_key="provider-secret")
    text = repr(settings)
    assert "super-secret" not in text
    assert "provider-secret" not in text
    # ...but are retrievable server-side when explicitly requested.
    assert settings.api_key.get_secret_value() == "super-secret"


def test_env_prefix_loads_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROMOKIT_MODEL", "claude-haiku-4-5-20251001")
    monkeypatch.setenv("PROMOKIT_TEMPERATURE", "0.2")
    settings = Settings()
    assert settings.model == "claude-haiku-4-5-20251001"
    assert settings.temperature == 0.2
