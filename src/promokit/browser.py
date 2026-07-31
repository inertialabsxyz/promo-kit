"""Browser lifecycle for poster rendering — **Phase 2b stub**.

`poster._render_html` opens `async_playwright()` and `chromium.launch()` on *every* render: a
full browser cold start per poster and several hundred MB resident per concurrent request, with
no pooling and no cap (production checklist blocker 3). Phase 2b replaces that with one browser
launched at startup and a bounded number of concurrent renders.

This module is the seam for that work, wired into `app.py`'s lifespan **now** so Phase 2b
implements only this file and `generators/poster.py`. Every function here is an inert no-op: the
service stays deployable and both gates stay green at the phase boundary, because the current
per-request Playwright launch keeps working untouched.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from promokit.config import Settings


async def start_browser(settings: Settings) -> None:
    """Launch the shared browser on app startup.

    Phase 2b stub — owner implements. Until then rendering launches its own browser per request,
    so there is nothing to start.
    """
    return None


async def stop_browser() -> None:
    """Close the shared browser on app shutdown.

    Phase 2b stub — owner implements. Nothing is started, so nothing needs closing.
    """
    return None


@asynccontextmanager
async def render_slot() -> AsyncIterator[None]:
    """Hold capacity for one poster render, bounded by ``Settings.max_concurrent_renders``.

    Phase 2b stub — owner implements. The no-op admits every caller immediately, which is exactly
    today's unbounded behaviour.
    """
    yield
