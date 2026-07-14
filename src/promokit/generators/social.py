"""Social copy generator.

Phase 2a stub — owner implements. Until then ``generate`` raises so the orchestrator surfaces
this asset as ``status:"error"`` while its siblings still return.
"""

from __future__ import annotations

from promokit.schemas import EventIn, Options, SocialAsset


class SocialGenerator:
    asset = "social"

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> SocialAsset:
        raise NotImplementedError("Phase 2a: social")
