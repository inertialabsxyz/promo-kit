"""EV-5 — Poster render (FR-3).

Over the golden set (including long titles/descriptions, missing fields, unicode/emoji, and
markup-significant characters) every poster must:
  * render at the declared dimensions (v0 default 1080 x 1350 px),
  * be non-empty, and
  * have text that does not clip or overflow its bounds.

Overflow is checked at the DOM level (document scroll size stays within the canvas and the title
region is not internally clipped after auto-fit) plus at the pixel level (the decoded PNG is exactly
1080 x 1350). Skips cleanly with an actionable message when Chromium is not installed.

A second test covers the hero itself: FR-3's poster artwork is generated from the event, so no two
golden events may render the same hero.
"""

from __future__ import annotations

import hashlib
import json
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest

from promokit.generators.artwork import ARTWORK_HEIGHT as HERO_HEIGHT
from promokit.generators.poster import POSTER_HEIGHT, POSTER_WIDTH, render_poster
from promokit.schemas import EventIn

SKIP_REASON = "Chromium not installed — run `uv run playwright install chromium` (make install)"

GOLDEN_PATH = Path(__file__).parent / "golden" / "events.json"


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


def _golden() -> list[dict[str, Any]]:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


@pytest.mark.asyncio
@pytest.mark.parametrize("record", _golden(), ids=lambda r: r["id"])
async def test_ev5_poster_renders_at_size_without_overflow(record: dict[str, Any]) -> None:
    event = EventIn(**record["event"])
    result = await render_poster(event)

    # Declared dimensions (FR-3), measured on the decoded PNG.
    assert _png_size(result.png) == (POSTER_WIDTH, POSTER_HEIGHT)
    assert (result.width, result.height) == (POSTER_WIDTH, POSTER_HEIGHT)

    # Non-empty.
    assert len(result.png) > 10_000, f"{record['id']} poster looks blank/empty"

    # No overflow: the document never scrolls beyond the poster bounds...
    assert result.scroll_width <= POSTER_WIDTH, f"{record['id']} overflows horizontally"
    assert result.scroll_height <= POSTER_HEIGHT, f"{record['id']} overflows vertically"
    # ...and the (variable-length) title is not clipped inside its region after auto-fit.
    assert not result.title_clipped, f"{record['id']} title is clipped"


def _hero_band(png: bytes) -> bytes:
    """The raw scanlines covering the hero, identifying the artwork and nothing else.

    Hashing the *whole* PNG proves nothing about the hero: each poster's panel carries a different
    title, so on the fixed-gradient predecessor all eighteen digests were already distinct while
    every hero was byte-identical. This slices the hero out instead.

    No pixel decode is needed. A PNG's IDAT stream is one scanline per row, each prefixed by its
    filter type, and a filter refers only to the row above — so the bytes for rows 0..HERO-1 are a
    function of the hero's pixels alone, whatever is painted below. Equal heroes give equal bytes
    (the encoder is deterministic), and different heroes give different bytes (filtering is
    invertible), which is exactly what a distinctness assertion needs.
    """
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    idat = b""
    channels = 0
    offset = 8
    while offset < len(png):
        (length,) = struct.unpack(">I", png[offset : offset + 4])
        tag = png[offset + 4 : offset + 8]
        if tag == b"IHDR":
            _, _, depth, colour_type, _, _, interlace = struct.unpack(
                ">IIBBBBB", png[offset + 8 : offset + 21]
            )
            assert (depth, interlace) == (8, 0), "expected 8-bit, non-interlaced"
            channels = {2: 3, 6: 4}[colour_type]  # truecolour, with or without alpha
        elif tag == b"IDAT":
            idat += png[offset + 8 : offset + 8 + length]
        offset += length + 12
    stride = 1 + POSTER_WIDTH * channels  # filter byte + pixels
    # The artwork's viewBox height is the hero's own height at the default panel height, so this
    # band is exactly the hero and none of the panel.
    return zlib.decompress(idat)[: HERO_HEIGHT * stride]


@pytest.mark.asyncio
async def test_ev5_every_golden_event_gets_visually_distinct_artwork() -> None:
    """The hero is generated from the event (FR-3), so no two golden events may share one.

    Seventeen of the eighteen golden events carry no ``imageUrl`` and the one that does points at a
    non-resolving host, so every hero here is generated artwork — against the fixed gradient this
    replaced, this assertion collapses to one digest eighteen ways.
    """
    heroes: dict[bytes, list[str]] = {}
    for record in _golden():
        result = await render_poster(EventIn(**record["event"]))
        heroes.setdefault(hashlib.sha256(_hero_band(result.png)).digest(), []).append(record["id"])

    shared = [ids for ids in heroes.values() if len(ids) > 1]
    assert not shared, f"golden events sharing one hero: {shared}"
