"""Unit tests for Settings — defaults and secret masking (NFR-3, NFR-6)."""

from __future__ import annotations

import pytest

from promokit.config import Settings
from promokit.generators.social import CADENCES, limit_for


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


def test_max_tokens_fits_the_largest_social_reply() -> None:
    # Regression: at max_tokens=1024 the model was truncated mid-caption while writing the three
    # Instagram variants, so the JSON reply had no closing brace and parsing raised. The cap must
    # hold the largest reply the social prompt can legitimately ask for: three captions at
    # Instagram's EV-2 ceiling, in one JSON object.
    ceiling = limit_for("instagram").max_chars
    # ~4 characters per token is a generous floor; emoji and hashtags tokenize worse than prose.
    floor = len(CADENCES) * ceiling // 4
    assert Settings().max_tokens >= floor, (
        f"max_tokens must fit {len(CADENCES)} Instagram captions of {ceiling} chars (>= {floor})"
    )


# The slowest single provider completion measured against the live provider over the golden set
# (Instagram, `long-description`) — see `docs/latency-baseline.md`. Every timeout below is sized
# against this number rather than guessed.
MEASURED_SLOWEST_COMPLETION_SECONDS = 25.7


def test_asset_timeout_exceeds_the_slowest_measured_generator() -> None:
    # Regression: at asset_timeout_seconds=20.0 the social slot timed out on *every* sampled live
    # request (20.06s at best, 26.58s median) and failed soft to status:"error" — invisibly, because
    # cassette replay is instant and the offline suite never sees a real round trip. A budget below
    # the slowest completion the service can legitimately produce guarantees that failure.
    assert Settings().asset_timeout_seconds > MEASURED_SLOWEST_COMPLETION_SECONDS


def test_provider_retry_window_fits_inside_the_asset_budget() -> None:
    # Architecture §11 requires provider errors to be "retried with backoff a small number of times
    # within the asset's timeout". Bound both halves: one attempt may not outlive the per-asset
    # budget, and the worst realistic retry path must still fit inside it.
    settings = Settings()
    # "Retried" is half the requirement: a budget of zero satisfies every bound below while
    # disabling retries altogether, so pin the floor as well as the ceiling.
    assert settings.provider_max_retries >= 1
    assert MEASURED_SLOWEST_COMPLETION_SECONDS < settings.provider_timeout_seconds
    assert settings.provider_timeout_seconds < settings.asset_timeout_seconds

    # Retryable errors (429/5xx/connection) fail fast, so the worst realistic path is that many
    # quick failures plus one full-length completion.
    fast_failure_with_backoff = 3.0
    window = settings.provider_max_retries * fast_failure_with_backoff
    window += MEASURED_SLOWEST_COMPLETION_SECONDS
    assert window <= settings.asset_timeout_seconds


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
