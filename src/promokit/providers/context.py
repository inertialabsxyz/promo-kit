"""Request-scoped provider injection.

The frozen ``Generator.generate(event, options, hint)`` signature takes no provider, and the
``REGISTRY`` holds singleton generator instances built at import time. So the orchestrator hands
each request's provider to its generators through a ``ContextVar``: it is set for the duration of
a request and read by whichever generator needs an LLM. ``ContextVar`` is task-local — the tasks
``asyncio.gather`` spawns each inherit a copy — so concurrent requests never see each other's
provider.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from promokit.providers.llm import LLMProvider

_current_provider: ContextVar[LLMProvider] = ContextVar("current_provider")


@contextmanager
def use_provider(provider: LLMProvider) -> Iterator[None]:
    """Bind ``provider`` as the request-scoped provider for the duration of the block."""
    token = _current_provider.set(provider)
    try:
        yield
    finally:
        _current_provider.reset(token)


def get_provider() -> LLMProvider:
    """Return the request-scoped provider. Generators call this from inside ``generate``.

    Raises ``LookupError`` if called outside a ``use_provider`` block — a programming error, not
    a runtime condition, so it fails loudly rather than silently degrading.
    """
    return _current_provider.get()
