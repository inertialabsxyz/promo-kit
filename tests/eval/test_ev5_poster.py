"""EV-5 — Poster render (FR-3).

Over the golden set (including long titles/descriptions, missing fields, unicode/emoji, and
markup-significant characters) every poster must:
  * render at the declared dimensions (v0 default 1080 x 1350 px),
  * be non-empty, and
  * have text that does not clip or overflow its bounds.

Overflow is checked at the DOM level (document scroll size stays within the canvas and the title
region is not internally clipped after auto-fit) plus at the pixel level (the decoded PNG is exactly
1080 x 1350). Skips cleanly with an actionable message when Chromium is not installed.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import pytest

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
