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
from promokit.observability import record_tokens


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
        # Both bounds are set explicitly, because the SDK's defaults (max_retries=2, a 600s
        # per-request timeout) are 30x the budget this call is supposed to fit inside — so a hung
        # attempt surfaced as `generator timed out` rather than as a retried failure (production
        # checklist blocker 6; architecture §11 "retried with backoff ... within the asset's
        # timeout").
        #
        # Sizing, from docs/latency-baseline.md Conclusion 2: retryable errors (429/5xx/529/
        # connection) fail fast, so the worst realistic path is a fast fail (~2s) + backoff (~1s)
        # + one full completion (25.7s max observed) ~= 29s, inside asset_timeout_seconds (45s).
        # Degenerate case: a hung first attempt burns the whole 35s per-attempt timeout, leaving
        # no room for a retry, so asyncio.wait_for fires at 45s and the asset fails soft with
        # "generator timed out" — correct FR-9 behaviour, not a regression.
        # Empty key → let the SDK fall back to its own ANTHROPIC_API_KEY env lookup.
        self._client = AsyncAnthropic(
            api_key=key or None,
            max_retries=settings.provider_max_retries,
            timeout=settings.provider_timeout_seconds,
        )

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


class TokenAccountingProvider:
    """Decorator that reports every completion's usage to the request's accumulator (NFR-5).

    ``Completion`` has always carried token counts and nothing read them (production checklist
    blocker 5). Counting here rather than inside each adapter means one implementation covers the
    Anthropic, cassette and stub providers alike, and neither the ``LLMProvider`` protocol nor
    ``complete()`` grows a parameter — both are contracts other phases depend on.
    """

    def __init__(self, inner: LLMProvider) -> None:
        self._inner = inner

    async def complete(self, system: str, user: str) -> Completion:
        completion = await self._inner.complete(system, user)
        record_tokens(completion.input_tokens, completion.output_tokens)
        return completion
