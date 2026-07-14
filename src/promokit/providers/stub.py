"""A trivial deterministic provider for tests where LLM *content* is irrelevant.

Used only for orchestrator fail-soft / EV-7 and contract-shape checks — never for quality or
sizing evals (those replay real cassettes). It performs no I/O and never hits the network.
"""

from __future__ import annotations

from promokit.providers.llm import Completion


class StubLLMProvider:
    """Returns fixed placeholder text and zero token usage for any prompt."""

    async def complete(self, system: str, user: str) -> Completion:
        return Completion(text="stub completion", input_tokens=0, output_tokens=0)
