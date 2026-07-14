"""Unit tests for the provider layer: factory selection, cassette determinism, context injection."""

from __future__ import annotations

from pathlib import Path

import pytest

from promokit.config import Settings
from promokit.providers import (
    CassetteLLMProvider,
    StubLLMProvider,
    get_llm_provider,
    get_provider,
    use_provider,
)
from promokit.providers.cassette import cassette_key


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
