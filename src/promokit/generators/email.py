"""Email draft generator.

Phase 2b stub — owner implements. Until then ``generate`` raises so the orchestrator surfaces
this asset as ``status:"error"`` while its siblings still return.
"""

from __future__ import annotations

from promokit.schemas import EmailAsset, EventIn, Options


class EmailGenerator:
    asset = "email"

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> EmailAsset:
        raise NotImplementedError("Phase 2b: email")
