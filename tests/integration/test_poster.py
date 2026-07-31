"""Integration tests for the poster generator (FR-3, EV-5) and its render lifecycle (blocker 3).

These render real HTML/CSS to PNG via Playwright/Chromium, so they are integration-level. If
Chromium is not installed the whole module is skipped with an actionable message rather than
failing — run ``make install`` (``uv run playwright install chromium``).
"""

from __future__ import annotations

import asyncio
import base64
import struct
import threading
import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from promokit import browser as browser_pool
from promokit.config import Settings
from promokit.generators import poster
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

# No image, so a render is pure local templating — the lifecycle tests below render several and
# care about the browser, not the hero.
PLAIN_EVENT = EventIn(title="Tea Tasting", description="Cake too.")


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


# --- Render lifecycle (production checklist blocker 3) ----------------------------------------


@pytest.mark.asyncio
async def test_two_sequential_renders_share_one_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    """One Chromium for the process, not one per request.

    Counting `async_playwright()` rather than comparing browser objects is what makes this a real
    regression guard: a `poster` that goes back to launching its own browser per render never
    reaches the pool at all, and the count is then 0 rather than 1.
    """
    await browser_pool.stop_browser()  # start cold, whatever ran before
    launches = 0
    real_async_playwright = browser_pool.async_playwright

    def counting_async_playwright() -> Any:
        nonlocal launches
        launches += 1
        return real_async_playwright()

    monkeypatch.setattr(browser_pool, "async_playwright", counting_async_playwright)

    await render_poster(PLAIN_EVENT)
    await render_poster(PLAIN_EVENT)

    assert launches == 1


@pytest.mark.asyncio
async def test_concurrent_renders_never_exceed_max_concurrent_renders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Chromium is ~300MB resident per concurrent render (architecture §9), so this bound is what
    # keeps peak memory a function of config rather than of how many callers arrive at once.
    limit = Settings().max_concurrent_renders
    await browser_pool.stop_browser()  # so the slot count is rebuilt from settings

    in_flight = 0
    peak = 0
    real_render_page = poster._render_page

    async def counting_render_page(*args: Any, **kwargs: Any) -> Any:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            return await real_render_page(*args, **kwargs)
        finally:
            in_flight -= 1

    monkeypatch.setattr(poster, "_render_page", counting_render_page)

    await asyncio.gather(*(render_poster(PLAIN_EVENT) for _ in range(limit * 3)))

    assert peak == limit


def _solid_png(rgb: tuple[int, int, int]) -> bytes:
    """A 1x1 PNG of one colour. `object-fit: cover` stretches it over the whole hero, so a poster
    that painted it cannot resemble one that did not."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)  # 1x1, 8-bit truecolour
    pixels = zlib.compress(b"\x00" + bytes(rgb))
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


@contextmanager
def _image_server(delay_seconds: float) -> Iterator[str]:
    """Serve one deliberately slow image from loopback — reachable, but not instantly.

    Local, so the suite stays offline: the point is a real image the browser must actually wait
    for, which `example.org` placeholders can never be.
    """
    body = _solid_png((255, 0, 255))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            time.sleep(delay_seconds)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass  # keep the test output clean

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/hero.png"
    finally:
        server.shutdown()
        server.server_close()


def _local_image_settings(timeout_seconds: float) -> Settings:
    """Settings that admit the loopback image server, with the image wait bounded for the test."""
    return Settings(
        brand_voice_allow_private_hosts=True, brand_voice_fetch_timeout_seconds=timeout_seconds
    )


@pytest.mark.asyncio
async def test_a_slow_remote_image_is_waited_for_and_painted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: the screenshot used to be taken before the event image loaded.

    `set_content(..., wait_until="domcontentloaded")` does not wait for an image, so the poster
    came back silently image-less. A test that only asserted "renders without crashing" passed
    throughout; comparing the pixels against the same poster with no image is what catches it.
    """
    monkeypatch.setattr(poster, "get_settings", lambda: _local_image_settings(5.0))

    with _image_server(delay_seconds=0.5) as image_url:
        with_image = await render_poster(PLAIN_EVENT.model_copy(update={"imageUrl": image_url}))
    without_image = await render_poster(PLAIN_EVENT)

    assert with_image.png != without_image.png, "the event image never made it into the poster"
    assert (with_image.width, with_image.height) == (POSTER_WIDTH, POSTER_HEIGHT)


@pytest.mark.asyncio
async def test_an_image_that_never_arrives_leaves_a_poster_without_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The wait is bounded: a slow or unreachable image costs the poster its hero, never the asset
    # (FR-9), and never leaves a half-painted image in the PNG.
    monkeypatch.setattr(poster, "get_settings", lambda: _local_image_settings(0.3))

    with _image_server(delay_seconds=30.0) as image_url:
        result = await render_poster(PLAIN_EVENT.model_copy(update={"imageUrl": image_url}))
    without_image = await render_poster(PLAIN_EVENT)

    assert result.png == without_image.png
    assert not result.title_clipped


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "image_url",
    ["http://169.254.169.254/hero.png", "http://127.0.0.1/hero.png", "file:///etc/passwd"],
)
async def test_an_image_url_the_policy_refuses_is_skipped_not_fatal(image_url: str) -> None:
    # A caller-supplied URL the render must not fetch costs the poster its hero, nothing more:
    # the asset still comes back ok, and the PNG is the one the template renders with no image.
    event = PLAIN_EVENT.model_copy(update={"imageUrl": image_url})

    asset = await PosterGenerator().generate(event, Options())

    assert asset.status == "ok"
    assert asset.imageUrl is not None
    png = base64.b64decode(asset.imageUrl.split(",", 1)[1])
    assert png == (await render_poster(PLAIN_EVENT)).png


@pytest.mark.asyncio
async def test_a_dead_browser_is_replaced_rather_than_handed_out_again() -> None:
    # Losing the browser (a crash, an OOM-killed child) must not fail every poster for the rest of
    # the process's life.
    first = await browser_pool.get_browser()
    await first.close()
    assert not first.is_connected()

    result = await render_poster(PLAIN_EVENT)

    assert (result.width, result.height) == (POSTER_WIDTH, POSTER_HEIGHT)
    assert await browser_pool.get_browser() is not first


@pytest.mark.asyncio
async def test_a_browser_that_will_not_launch_does_not_stop_the_service_starting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Startup must survive an unlaunchable Chromium: three of the four generators need no
    browser, so a launch failure belongs in the poster's own slot (FR-9), not in the lifespan.
    Without this the whole service would refuse to start and every asset would be lost."""
    await browser_pool.stop_browser()

    def refuses_to_launch() -> Any:
        raise RuntimeError("chromium is missing")

    monkeypatch.setattr(browser_pool, "async_playwright", refuses_to_launch)

    await browser_pool.start_browser(Settings())  # must not raise

    # ...and the failure is not cached: once the browser can launch again, renders resume.
    monkeypatch.undo()
    result = await render_poster(PLAIN_EVENT)
    assert (result.width, result.height) == (POSTER_WIDTH, POSTER_HEIGHT)
