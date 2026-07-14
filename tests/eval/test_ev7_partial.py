"""EV-7 — Partial results (FR-9).

With one generator forced to fail, the orchestrator must still return the other three assets and
report ``status:"error"`` for the failed one — the overall kit is always assembled. Because every
real generator is a stub in Phase 1, we inject passing/failing test doubles into the registry.
"""

from __future__ import annotations

import pytest

from promokit.orchestrator import build_promo_kit
from promokit.providers import StubLLMProvider
from promokit.schemas import (
    EmailAsset,
    EventIn,
    LandingAsset,
    Options,
    PosterAsset,
    PromoKitRequest,
    SocialAsset,
    SocialVariant,
)

ASSET_NAMES = ["social", "poster", "landing", "email"]


def _ok_asset(name: str) -> object:
    if name == "social":
        return SocialAsset(
            status="ok",
            variants=[SocialVariant(variant="announce", platform="instagram", text="hi")],
        )
    if name == "poster":
        return PosterAsset(status="ok", imageUrl="https://x/p.png", templateId="default")
    if name == "landing":
        return LandingAsset(
            status="ok", metaTitle="t", metaDescription="d", bodyHtml="<p>b</p>", jsonLd={}
        )
    return EmailAsset(status="ok", subject="s", bodyHtml="<p>b</p>")


class _FakeGenerator:
    """A generator double that returns a fixed ok asset — or raises when it is the failing one."""

    def __init__(self, name: str, *, fail: bool) -> None:
        self.asset = name
        self._fail = fail

    async def generate(self, event: EventIn, options: Options, hint: str | None = None) -> object:
        if self._fail:
            raise RuntimeError(f"forced failure in {self.asset}")
        return _ok_asset(self.asset)


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ASSET_NAMES)
async def test_one_failure_does_not_sink_the_others(
    monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    registry = {name: _FakeGenerator(name, fail=(name == failing)) for name in ASSET_NAMES}
    monkeypatch.setattr("promokit.orchestrator.REGISTRY", registry)

    request = PromoKitRequest(event=EventIn(title="Jazz Night", description="Live jazz."))
    response = await build_promo_kit(request, StubLLMProvider())

    slots = {
        "social": response.assets.social,
        "poster": response.assets.poster,
        "landing": response.assets.landing,
        "email": response.assets.email,
    }
    assert slots[failing].status == "error"
    assert slots[failing].message
    for name, asset in slots.items():
        if name != failing:
            assert asset.status == "ok", f"{name} should still return while {failing} failed"
