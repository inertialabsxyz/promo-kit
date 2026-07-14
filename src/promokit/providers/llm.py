"""The swappable LLM layer (architecture §3 "Provider adapters").

An ``LLMProvider`` is any object with an async ``complete`` method. Generators depend only on
this Protocol, so the model vendor is config, not code (NFR-3). ``AnthropicProvider`` is the
default real adapter, pinned to a fixed model + fixed temperature for reproducible evals
(requirements §12).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from anthropic import AsyncAnthropic
from anthropic.types import TextBlock

from promokit.config import Settings


@dataclass(frozen=True)
class Completion:
    """One LLM response: the generated text plus token usage for cost accounting (NFR-5)."""

    text: str
    input_tokens: int
    output_tokens: int


@runtime_checkable
class LLMProvider(Protocol):
    """The frozen provider contract. Given a system prompt and user content, return text +
    usage. The pinned model/temperature live on ``Settings`` (the single source of truth);
    implementations read them from there so the live call and the cassette key stay in
    agreement."""

    async def complete(self, system: str, user: str) -> Completion: ...


class AnthropicProvider:
    """Real provider backed by ``AsyncAnthropic``, pinned to ``Settings.model`` and a fixed
    temperature (requirements §12). The provider key stays server-side (NFR-6)."""

    def __init__(self, settings: Settings) -> None:
        self._model = settings.model
        self._temperature = settings.temperature
        self._max_tokens = settings.max_tokens
        key = settings.anthropic_api_key.get_secret_value()
        # Empty key → let the SDK fall back to its own ANTHROPIC_API_KEY env lookup.
        self._client = AsyncAnthropic(api_key=key or None)

    async def complete(self, system: str, user: str) -> Completion:
        message = await self._client.messages.create(
            model=self._model,
            max_tokens=self._max_tokens,
            temperature=self._temperature,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(block.text for block in message.content if isinstance(block, TextBlock))
        return Completion(
            text=text,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
        )
