"""Browser lifecycle for poster rendering (production checklist blocker 3, architecture §9).

One Chromium serves the whole process: launched from `app.py`'s lifespan on startup, closed on
shutdown, and reused by every render in between. Previously `poster._render_html` opened
`async_playwright()` and `chromium.launch()` on *every* render, so ten simultaneous
`POST /promokit` calls meant ten Chromium processes — several hundred MB resident each — and the
container OOMed before the per-asset timeout fired.

Two things bound that now: the browser is shared, and `render_slot` admits only
`Settings.max_concurrent_renders` renders at a time, so peak memory is a function of config
rather than of caller behaviour (the concurrency/memory decision Phase 1 froze in `config.py`).

Direct callers that never run a lifespan (`render_poster` in a script, the EV-5 eval) still work:
`get_browser` launches one on first use. Everything here is bound to the event loop that created
it — Playwright objects and `asyncio` primitives both are — so state from a finished loop is
dropped rather than reused.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass

from playwright.async_api import Browser, Playwright, async_playwright

from promokit.config import Settings, get_settings


@dataclass
class _State:
    """The shared browser, its concurrency bound, and the loop both belong to."""

    loop: asyncio.AbstractEventLoop
    semaphore: asyncio.Semaphore
    lock: asyncio.Lock
    playwright: Playwright | None = None
    browser: Browser | None = None


_state: _State | None = None


def _new_state(max_concurrent_renders: int) -> _State:
    return _State(
        loop=asyncio.get_running_loop(),
        semaphore=asyncio.Semaphore(max_concurrent_renders),
        lock=asyncio.Lock(),
    )


def _current_state() -> _State:
    """The state for the running loop, created on first use.

    Recreated when the running loop is not the one that owns the current state: a Playwright
    browser, a `Semaphore` and a `Lock` are all bound to the loop that created them, so reusing
    one across loops raises rather than renders. This is the lazy path for callers with no
    lifespan; it is synchronous, so there is no await between the check and the assignment.
    """
    global _state
    if _state is None or _state.loop is not asyncio.get_running_loop():
        _state = _new_state(get_settings().max_concurrent_renders)
    return _state


async def start_browser(settings: Settings) -> None:
    """Launch the shared browser on app startup."""
    global _state
    _state = _new_state(settings.max_concurrent_renders)
    try:
        await get_browser()
    except Exception:
        # A browser that will not launch must not stop the service starting: the other three
        # generators need no browser, and the poster's failure belongs in the poster's own slot
        # (FR-9). The first render retries the launch and surfaces the real error there.
        await _discard(_state)


async def stop_browser() -> None:
    """Close the shared browser on app shutdown."""
    global _state
    state, _state = _state, None
    if state is not None:
        await _discard(state)


async def get_browser() -> Browser:
    """The shared Chromium, launched on first use and relaunched if it died.

    A browser can be lost between requests (a crash, an OOM-killed child). Without the
    `is_connected` check that would fail *every* subsequent poster for the life of the process,
    so a dead browser is discarded and replaced rather than handed out again.
    """
    state = _current_state()
    if state.browser is not None and state.browser.is_connected():
        return state.browser
    async with state.lock:
        # Re-checked under the lock: a concurrent render may already have relaunched it.
        if state.browser is not None and state.browser.is_connected():
            return state.browser
        await _discard(state)
        state.playwright = await async_playwright().start()
        state.browser = await state.playwright.chromium.launch()
        return state.browser


@asynccontextmanager
async def render_slot() -> AsyncIterator[None]:
    """Hold capacity for one poster render, bounded by ``Settings.max_concurrent_renders``."""
    async with _current_state().semaphore:
        yield


async def _discard(state: _State) -> None:
    """Tear down whatever the state holds, leaving it launchable again.

    Failures are suppressed because this is also the path for a browser that has *already* failed
    — a dead browser's `close()` raising must not mask the real error or block shutdown.
    """
    browser, playwright = state.browser, state.playwright
    state.browser = None
    state.playwright = None
    if browser is not None:
        with suppress(Exception):
            await browser.close()
    if playwright is not None:
        with suppress(Exception):
            await playwright.stop()
