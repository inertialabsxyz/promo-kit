"""The FROZEN generator interface + registry.

Every asset generator conforms to the ``Generator`` Protocol: it exposes an ``asset`` name and an
async ``generate`` that returns its typed asset model with ``status="ok"`` on success, or **raises**
on failure — the orchestrator turns the exception into a ``status="error"`` asset (FR-9). A
generator obtains the request's LLM provider via ``providers.get_provider()`` (see
``providers/context.py``); the provider is not a ``generate`` argument.

``REGISTRY`` maps each asset key to its generator instance. This interface and registry are frozen
after Phase 1: Phase 2 owners implement the stub bodies but do not touch this file.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from promokit.generators.email import EmailGenerator
from promokit.generators.landing import LandingGenerator
from promokit.generators.poster import PosterGenerator
from promokit.generators.social import SocialGenerator
from promokit.schemas import AssetResult, EventIn, Options


@runtime_checkable
class Generator(Protocol):
    """Structural contract every asset generator satisfies."""

    asset: str

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> AssetResult: ...


REGISTRY: dict[str, Generator] = {
    "social": SocialGenerator(),
    "poster": PosterGenerator(),
    "landing": LandingGenerator(),
    "email": EmailGenerator(),
}
