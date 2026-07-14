"""Provider package: the swappable LLM layer and the factory that selects one by config."""

from __future__ import annotations

from promokit.config import Settings
from promokit.providers.cassette import CassetteLLMProvider, record_enabled
from promokit.providers.context import get_provider, use_provider
from promokit.providers.llm import AnthropicProvider, Completion, LLMProvider
from promokit.providers.stub import StubLLMProvider

__all__ = [
    "AnthropicProvider",
    "CassetteLLMProvider",
    "Completion",
    "LLMProvider",
    "StubLLMProvider",
    "get_llm_provider",
    "get_provider",
    "use_provider",
]


def get_llm_provider(settings: Settings) -> LLMProvider:
    """Select an ``LLMProvider`` by ``settings.provider`` (``anthropic`` | ``cassette`` | ``stub``).

    ``cassette`` replays offline by default; in record mode it wraps the real Anthropic provider.
    """
    provider = settings.provider.lower()
    if provider == "anthropic":
        return AnthropicProvider(settings)
    if provider == "cassette":
        real = AnthropicProvider(settings) if record_enabled() else None
        return CassetteLLMProvider(
            cassette_dir=settings.cassette_dir,
            model=settings.model,
            temperature=settings.temperature,
            real_provider=real,
        )
    if provider == "stub":
        return StubLLMProvider()
    raise ValueError(f"Unknown provider {settings.provider!r} (expected anthropic|cassette|stub)")
