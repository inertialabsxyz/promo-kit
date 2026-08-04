"""Unit tests for the provider layer: factory selection, cassette determinism, context injection."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from anthropic import omit
from anthropic.types import TextBlock
from pydantic import SecretStr

from promokit.config import Settings
from promokit.generators import email, social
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
from promokit.providers.llm import Completion, JSONSchema, TokenAccountingProvider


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

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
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


# --- Structured outputs (the social/email JSON parse failure) ----------------------------------


class _RecordingMessages:
    """Captures the kwargs the adapter sends, so the request shape can be asserted offline."""

    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return SimpleNamespace(
            content=[TextBlock(type="text", text='{"announce":"a","mid":"m","lastcall":"l"}')],
            usage=SimpleNamespace(input_tokens=1, output_tokens=2),
        )


def _adapter_with_recorder() -> tuple[AnthropicProvider, _RecordingMessages]:
    provider = AnthropicProvider(Settings(anthropic_api_key=SecretStr("k")))
    recorder = _RecordingMessages()
    provider._client = SimpleNamespace(messages=recorder)  # type: ignore[assignment]
    return provider, recorder


@pytest.mark.asyncio
async def test_a_schema_is_sent_as_output_config_so_the_api_constrains_the_response() -> None:
    """The regression guard for social failing on live traffic with unparseable JSON.

    The generators parse the model's reply with ``json.loads``. Asking for JSON in the prompt and
    hoping is not a contract: roughly one live generation in thirty came back malformed — enough
    for a playful caption carrying an unescaped quote — and the parse failure failed the whole
    asset soft (FR-9) for a problem the caller did not have. No offline test could catch it,
    because a cassette can only replay a reply that already parsed.

    What is assertable here is the mechanism: the schema must reach the API as ``output_config``,
    which is what makes the response *constrained* rather than merely requested.
    """
    provider, recorder = _adapter_with_recorder()

    await provider.complete("sys", "usr", social.VARIANTS_SCHEMA)

    assert recorder.kwargs["output_config"] == {
        "format": {"type": "json_schema", "schema": social.VARIANTS_SCHEMA}
    }


@pytest.mark.asyncio
async def test_no_schema_means_no_output_config_rather_than_an_empty_one() -> None:
    # Landing's polish is free text; sending an empty format would constrain it to nothing.
    provider, recorder = _adapter_with_recorder()

    await provider.complete("sys", "usr")

    assert recorder.kwargs["output_config"] is omit


@pytest.mark.parametrize("schema", [social.VARIANTS_SCHEMA, email.DRAFT_SCHEMA])
def test_each_json_parsing_generator_declares_a_strict_schema(schema: dict[str, Any]) -> None:
    """Both generators that call ``json.loads`` must constrain the reply, or the bug returns.

    ``additionalProperties: False`` plus a full ``required`` list is what makes the reply
    addressable without defensive parsing — a schema that permits extra keys or omits required
    ones would still satisfy the API while leaving the parser guessing.
    """
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])


def test_the_schema_matches_the_cadences_the_generator_reads() -> None:
    # The schema and CADENCES must not drift apart: the API would happily return a valid object
    # missing the key `parse_variants` then raises on.
    assert set(social.VARIANTS_SCHEMA["properties"]) == set(social.CADENCES)
