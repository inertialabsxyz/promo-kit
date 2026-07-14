"""Integration tests for the poster generator (FR-3, EV-5).

These render real HTML/CSS to PNG via Playwright/Chromium, so they are integration-level. If
Chromium is not installed the whole module is skipped with an actionable message rather than
failing — run ``make install`` (``uv run playwright install chromium``).
"""

from __future__ import annotations

import base64
import struct

import pytest

from promokit.generators.poster import (
    DEFAULT_TEMPLATE_ID,
    POSTER_HEIGHT,
    POSTER_WIDTH,
    PosterGenerator,
    render_poster,
)
from promokit.schemas import EventIn, Options

SKIP_REASON = "Chromium not installed — run `uv run playwright install chromium` (make install)"


def _chromium_ready() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            browser.close()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _chromium_ready(), reason=SKIP_REASON)

# A representative golden event with title, date, and image (FR-3 fills all three).
JAZZ_EVENT = EventIn(
    title="Jazz Night at the Old Mill",
    description="An intimate evening of live jazz.",
    imageUrl="https://example.org/img/jazz-night.jpg",
    category="Music",
    eventDate="2026-08-01T19:00:00+01:00",
    venue="The Old Mill, Riverside Hall",
    price="£15",
)


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


@pytest.mark.asyncio
async def test_render_poster_produces_nonempty_1080x1350_png() -> None:
    result = await render_poster(JAZZ_EVENT)
    width, height = _png_size(result.png)
    assert (width, height) == (POSTER_WIDTH, POSTER_HEIGHT)
    assert len(result.png) > 10_000, "poster PNG looks blank/empty"


@pytest.mark.asyncio
async def test_generate_returns_ok_poster_asset_with_data_url() -> None:
    asset = await PosterGenerator().generate(JAZZ_EVENT, Options())
    assert asset.status == "ok"
    assert asset.templateId == DEFAULT_TEMPLATE_ID
    assert asset.imageUrl is not None
    assert asset.imageUrl.startswith("data:image/png;base64,")

    png = base64.b64decode(asset.imageUrl.split(",", 1)[1])
    assert _png_size(png) == (POSTER_WIDTH, POSTER_HEIGHT)


@pytest.mark.asyncio
async def test_generate_no_longer_raises_not_implemented() -> None:
    # The Phase 1 stub raised NotImplementedError; a call must now succeed.
    asset = await PosterGenerator().generate(
        EventIn(title="Tea", description="Cake too."), Options()
    )
    assert asset.status == "ok"
