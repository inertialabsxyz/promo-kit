"""The poster hero image is bounded in bytes as well as in address (architecture §10).

Phase 2b gave ``event.imageUrl`` `brandvoice`'s scheme/address policy but could not give it a size
cap: ``config.py`` was a frozen Phase-1 contract, and the only existing byte cap
(``brand_voice_max_bytes``, 1MB) is sized for a *post*, so reusing it would have rejected the
legitimate 1080x1350 photographic heroes the poster exists to render. The integration phase adds
``poster_image_max_bytes`` and enforces it here.

The image is served from loopback so the suite stays offline, and every assertion is made against
the same poster rendered with no image at all — "renders without crashing" is exactly the assertion
that stayed green while the hero silently went missing, so it is not used.
"""

from __future__ import annotations

import struct
import threading
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from promokit.config import Settings
from promokit.generators import poster
from promokit.generators.poster import (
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
            pw.chromium.launch().close()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _chromium_ready(), reason=SKIP_REASON)

PLAIN_EVENT = EventIn(title="Tea Tasting", description="Cake too.")


def _magenta_png(padding_bytes: int = 0) -> bytes:
    """A 1x1 magenta PNG, optionally inflated by a ``tEXt`` chunk of ``padding_bytes``.

    Padding rather than a larger image keeps the *pixels* identical whatever the byte size, so a
    render that drops the image for being oversized cannot be confused with one that painted a
    different picture. ``object-fit: cover`` stretches the single pixel over the whole hero.
    """

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    body = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\xff"))
    )
    if padding_bytes:
        body += chunk(b"teXt", b"pad\x00" + b"p" * padding_bytes)
    return body + chunk(b"IEND", b"")


@contextmanager
def _image_server(body: bytes, redirect_to: str | None = None) -> Iterator[str]:
    """Serve ``body`` from loopback at ``/hero.png``, optionally behind a 302 at ``/redirect``."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/redirect" and redirect_to is not None:
                self.send_response(302)
                self.send_header("Location", redirect_to)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _settings(max_bytes: int) -> Settings:
    """Settings admitting the loopback image server, with the byte cap set for the test."""
    return Settings(
        brand_voice_allow_private_hosts=True,
        brand_voice_fetch_timeout_seconds=5.0,
        poster_image_max_bytes=max_bytes,
    )


async def _render_with(image_url: str) -> bytes:
    return (await render_poster(PLAIN_EVENT.model_copy(update={"imageUrl": image_url}))).png


@pytest.mark.asyncio
async def test_an_image_within_the_cap_is_still_painted(monkeypatch: pytest.MonkeyPatch) -> None:
    # The cap must not cost the base path its hero — this is the assertion that would have failed
    # had `brand_voice_max_bytes` been reused for a photographic image.
    monkeypatch.setattr(poster, "get_settings", lambda: _settings(200_000))

    with _image_server(_magenta_png(padding_bytes=100_000)) as origin:
        painted = await _render_with(f"{origin}/hero.png")
    without_image = (await render_poster(PLAIN_EVENT)).png

    assert painted != without_image, "an in-cap image never made it into the poster"


@pytest.mark.asyncio
async def test_an_image_over_the_cap_is_dropped_not_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same URL, the same pixels, the same server — only the cap changes.

    Isolating the cap this way is what makes the comparison mean something: the two renders differ
    for exactly one reason, so a guard that silently stopped enforcing the cap fails here.
    Over the cap the fetch is aborted, and the poster still comes back at full size (FR-9).
    """
    payload = _magenta_png(padding_bytes=100_000)

    with _image_server(payload) as origin:
        monkeypatch.setattr(poster, "get_settings", lambda: _settings(200_000))
        painted = await _render_with(f"{origin}/hero.png")
        monkeypatch.setattr(poster, "get_settings", lambda: _settings(10_000))
        result = await render_poster(
            PLAIN_EVENT.model_copy(update={"imageUrl": f"{origin}/hero.png"})
        )

    assert result.png != painted, "an oversized image was rendered anyway"
    assert (result.width, result.height) == (POSTER_WIDTH, POSTER_HEIGHT)
    assert not result.title_clipped


@pytest.mark.asyncio
async def test_an_oversized_image_still_yields_an_ok_poster_asset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The cap costs the poster its hero, never the asset: rejecting the image must not turn into a
    # `status:"error"` slot (FR-9).
    monkeypatch.setattr(poster, "get_settings", lambda: _settings(10_000))

    with _image_server(_magenta_png(padding_bytes=100_000)) as origin:
        asset = await PosterGenerator().generate(
            PLAIN_EVENT.model_copy(update={"imageUrl": f"{origin}/hero.png"}), Options()
        )

    assert asset.status == "ok"
    assert asset.imageUrl is not None
    assert asset.imageUrl.startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_the_cap_survives_a_redirect_and_so_does_the_address_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A redirected image is still fetched, and still capped.

    The guard walks redirect hops itself rather than letting the browser follow them, because
    `continue_` would follow a vetted URL's redirect straight to an unvetted one. This pins both
    halves: the hop is followed (so a legitimate http->https redirect still paints), and the cap
    applies to what the *final* hop returns, not to the empty 302 body.
    """
    monkeypatch.setattr(poster, "get_settings", lambda: _settings(200_000))
    payload = _magenta_png(padding_bytes=100_000)

    with _image_server(payload, redirect_to="/hero.png") as origin:
        painted = await _render_with(f"{origin}/redirect")
        monkeypatch.setattr(poster, "get_settings", lambda: _settings(10_000))
        capped = await _render_with(f"{origin}/redirect")
    without_image = (await render_poster(PLAIN_EVENT)).png

    assert painted != without_image, "the redirect was never followed"
    assert capped != painted, "the cap was not applied past the redirect"
