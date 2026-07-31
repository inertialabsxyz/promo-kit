"""Unit tests for the provider layer: factory selection, cassette determinism, context injection."""

from __future__ import annotations

from pathlib import Path

import pytest

from promokit.config import Settings
from promokit.observability import asset_token_scope, new_correlation_id
from promokit.providers import (
    AnthropicProvider,
    CassetteLLMProvider,
    StubLLMProvider,
    get_llm_provider,
    get_provider,
    use_provider,
)
from promokit.providers.cassette import cassette_key
from promokit.providers.llm import Completion, TokenAccountingProvider


def test_factory_selects_stub() -> None:
    provider = get_llm_provider(Settings(provider="stub"))
    assert isinstance(provider, StubLLMProvider)


def test_factory_rejects_unknown_provider() -> None:
    with pytest.raises(ValueError):
        get_llm_provider(Settings(provider="mystery"))


def test_cassette_key_is_deterministic_and_prompt_sensitive() -> None:
    a = cassette_key("claude-sonnet-5", 0.0, "sys", "user")
    b = cassette_key("claude-sonnet-5", 0.0, "sys", "user")
    c = cassette_key("claude-sonnet-5", 0.0, "sys", "user tweaked")
    assert a == b
    assert a != c


@pytest.mark.asyncio
async def test_cassette_replay_missing_is_hard_error(tmp_path: Path) -> None:
    provider = CassetteLLMProvider(tmp_path, model="claude-sonnet-5", temperature=0.0)
    with pytest.raises(FileNotFoundError):
        await provider.complete("sys", "user")


@pytest.mark.asyncio
async def test_stub_provider_returns_fixed_completion() -> None:
    completion = await StubLLMProvider().complete("sys", "user")
    assert completion.text
    assert completion.input_tokens == 0


def test_get_provider_outside_context_raises() -> None:
    with pytest.raises(LookupError):
        get_provider()


def test_use_provider_binds_and_restores() -> None:
    stub = StubLLMProvider()
    with use_provider(stub):
        assert get_provider() is stub
    with pytest.raises(LookupError):
        get_provider()


# --- Provider retry is configured, not inherited (blocker 6, architecture §11) -----------------


def test_anthropic_client_takes_max_retries_and_timeout_from_config() -> None:
    # Regression test for blocker 6: neither was passed, so the SDK's defaults (max_retries=2 and
    # a 600s per-request read timeout) applied by accident — 30x the budget the call must fit in.
    settings = Settings(provider_max_retries=1, provider_timeout_seconds=35.0)
    client = AnthropicProvider(settings)._client

    assert client.max_retries == 1
    assert client.timeout == 35.0


def test_anthropic_client_tracks_config_rather_than_hard_coding_the_numbers() -> None:
    client = AnthropicProvider(
        Settings(provider_max_retries=3, provider_timeout_seconds=12.5)
    )._client

    assert client.max_retries == 3
    assert client.timeout == 12.5


def test_retry_window_fits_inside_the_asset_timeout() -> None:
    # docs/latency-baseline.md Conclusion 2: one per-attempt timeout must leave room inside the
    # per-asset budget, or a retried failure can only ever surface as `generator timed out`.
    settings = Settings()
    assert settings.provider_timeout_seconds < settings.asset_timeout_seconds


# --- Token accounting wraps any provider (NFR-5, EV-14) ---------------------------------------


class _UsageProvider:
    """A provider double that reports fixed, non-zero usage."""

    async def complete(self, system: str, user: str) -> Completion:
        return Completion(text="ok", input_tokens=120, output_tokens=34)


@pytest.mark.asyncio
async def test_token_accounting_provider_records_usage_and_passes_the_completion_through() -> None:
    new_correlation_id()
    provider = TokenAccountingProvider(_UsageProvider())

    with asset_token_scope() as usage:
        completion = await provider.complete("sys", "user")
        await provider.complete("sys", "user again")

    assert completion.text == "ok"
    assert (usage.input_tokens, usage.output_tokens) == (240, 68)
