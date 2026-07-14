"""SEO landing-content generator.

Phase 2c stub — owner implements. Until then ``generate`` raises so the orchestrator surfaces
this asset as ``status:"error"`` while its siblings still return.
"""

from __future__ import annotations

from promokit.schemas import EventIn, LandingAsset, Options


class LandingGenerator:
    asset = "landing"

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> LandingAsset:
        raise NotImplementedError("Phase 2c: landing")
