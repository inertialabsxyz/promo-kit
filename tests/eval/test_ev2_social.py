"""EV-2 — Social sizing (FR-2).

Over the frozen golden set, every social variant must respect its platform's hard limits:
Instagram ≤ 2,200 characters and ≤ 30 hashtags; X ≤ 280 characters total. Content is replayed
from committed cassettes recorded once against the pinned model at fixed temperature (§12), so the
eval is deterministic and offline.

This eval is RED until the social cassettes are recorded — a missing cassette is a deliberate hard
error (``CassetteLLMProvider`` never falls back to the network), so do not weaken it to pass. It is
not part of ``make check``; ``make test-eval`` is the pre-PR gate.

Record once, then commit the results:

    PROMOKIT_RECORD=1 ANTHROPIC_API_KEY=sk-... uv run pytest \
        tests/eval/test_ev2_social.py tests/integration/test_social_api.py

The cassettes land in ``tests/eval/cassettes/social/``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from promokit.config import Settings
from promokit.generators.social import SocialGenerator, count_hashtags
from promokit.providers import CassetteLLMProvider
from promokit.providers.cassette import record_enabled
from promokit.providers.context import use_provider
from promokit.providers.llm import AnthropicProvider, LLMProvider
from promokit.schemas import EventIn, Options

SOCIAL_CASSETTE_DIR = Path(__file__).parent / "cassettes" / "social"
PLATFORMS = ["instagram", "x"]


def _social_cassette_provider() -> LLMProvider:
    settings = Settings()
    real = AnthropicProvider(settings) if record_enabled() else None
    return CassetteLLMProvider(
        cassette_dir=SOCIAL_CASSETTE_DIR,
        model=settings.model,
        temperature=settings.temperature,
        real_provider=real,
    )


async def _generate(event: EventIn) -> list[Any]:
    with use_provider(_social_cassette_provider()):
        asset = await SocialGenerator().generate(event, Options(platforms=PLATFORMS))
    assert asset.status == "ok"
    return asset.variants


@pytest.mark.asyncio
async def test_every_variant_respects_platform_limits(
    golden_events: list[dict[str, Any]],
) -> None:
    for record in golden_events:
        event = EventIn(**record["event"])
        for variant in await _generate(event):
            where = f"{record['id']}/{variant.platform}/{variant.variant}"
            if variant.platform == "x":
                assert len(variant.text) <= 280, f"{where}: X over 280 chars"
            else:
                assert len(variant.text) <= 2200, f"{where}: Instagram over 2200 chars"
                assert count_hashtags(variant.text) <= 30, f"{where}: Instagram over 30 hashtags"
