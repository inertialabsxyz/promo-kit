"""Poster image generator.

Phase 2d stub — owner implements. Until then ``generate`` raises so the orchestrator surfaces
this asset as ``status:"error"`` while its siblings still return.
"""

from __future__ import annotations

from promokit.schemas import EventIn, Options, PosterAsset


class PosterGenerator:
    asset = "poster"

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> PosterAsset:
        raise NotImplementedError("Phase 2d: poster")
