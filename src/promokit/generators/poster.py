"""Poster image generator (FR-3, architecture §7 "Poster", D4).

Renders an HTML/CSS template filled with the event's image, title, and date to a PNG via a headless
browser (Playwright/Chromium). The v0 default template renders at **1080 x 1350 px (4:5 portrait)**
so the poster doubles as a native Instagram in-feed image. Per-template styling (colours, fonts,
logo) is exposed as CSS variables; templates are selectable by ``templateId``. This generator uses
no LLM — it is deterministic templating — and never invents event facts (EV-8, D2): only the
supplied title, date, and image are placed into the template.

The hero's base layer is procedural artwork derived from the event (`generators/artwork.py`), with
the host's image layered over it when one loads. That layering is what makes every image failure
path — no URL, a URL the policy refuses, an image that misses the bounded wait — degrade to a
poster that still looks like this event's, without the render lifecycle below knowing about it.

The rendered PNG is returned inline as a ``data:`` URL (architecture §9: with no object store the
service returns base64/data and lets the host store it), so promo-kit stays stateless.

Rendering runs on the process-wide browser in `promokit.browser` — a render costs a page, not a
Chromium cold start, and `render_slot` caps how many run at once (checklist blocker 3). The
host-supplied ``imageUrl`` is untrusted: it is checked against the same scheme/address policy
`brandvoice` applies to brand-voice links before the page is allowed to fetch it, held to
``poster_image_max_bytes`` when it comes back, and the render waits for it under a bounded
timeout, so the screenshot is never taken before the image paints.
"""

from __future__ import annotations

import asyncio
import base64
import html
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Route
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from promokit import browser

# The image policy is `brandvoice`'s, not a second copy of it: one URL-fetch policy, one
# implementation, so the two cannot drift. `brandvoice.py` is frozen after Phase 1, so its helper
# cannot be promoted to a public name in this phase — it is imported under one here instead.
from promokit.brandvoice import _is_fetchable as _passes_address_policy
from promokit.config import Settings, get_settings
from promokit.generators.artwork import build_artwork_svg, build_theme_css
from promokit.schemas import EventIn, Options, PosterAsset

# Declared v0 poster dimensions (FR-3): 1080 x 1350 px, 4:5 portrait.
POSTER_WIDTH = 1080
POSTER_HEIGHT = 1350

DEFAULT_TEMPLATE_ID = "default"
_TITLE_MIN_FONT = 24  # floor for the auto-fit shrink so long titles still fit their region
# Matches `brandvoice._MAX_REDIRECTS`: enough for the usual http->https / bare->www hops without
# becoming a redirect treadmill inside the render's own budget.
_MAX_IMAGE_REDIRECTS = 3


@dataclass(frozen=True)
class RenderResult:
    """A rendered poster plus the layout metrics EV-5 checks (dimensions + no overflow)."""

    png: bytes
    width: int
    height: int
    scroll_width: int
    scroll_height: int
    title_clipped: bool
    template_id: str


def _template_dir() -> Path:
    """Resolve the poster template directory (NFR-3: configurable, not hard-coded).

    Uses the configured path when it exists (relative to the service's working directory, as in
    the container), otherwise falls back to the repo-root ``templates/poster`` so tests and local
    runs work regardless of the current directory.
    """
    configured = get_settings().poster_template_dir
    if configured.exists():
        return configured
    return Path(__file__).resolve().parents[3] / "templates" / "poster"


def available_templates() -> set[str]:
    """The set of selectable ``templateId`` values (one per ``*.html`` in the template dir)."""
    return {p.stem for p in _template_dir().glob("*.html")}


def _resolve_template_id(template_id: str | None, hint: str | None) -> str:
    """Pick a template. An explicit id wins; otherwise a steering ``hint`` that names a known
    template selects it (FR-7); otherwise the default. Unknown ids fall back to the default."""
    known = available_templates()
    if template_id and template_id in known:
        return template_id
    if hint:
        for candidate in known:
            if candidate.lower() in hint.lower():
                return candidate
    return DEFAULT_TEMPLATE_ID


def _load_template(template_id: str) -> str:
    path = _template_dir() / f"{template_id}.html"
    return path.read_text(encoding="utf-8")


def _format_date(event_date: str | None) -> str | None:
    """Human-readable date/time from the ISO 8601 input. Returns the raw string if it cannot be
    parsed, and ``None`` when no date was supplied — never invents a date (EV-8)."""
    if not event_date:
        return None
    try:
        dt = datetime.fromisoformat(event_date)
    except ValueError:
        return event_date
    return f"{dt.day} {dt.strftime('%B %Y')} · {dt.strftime('%H:%M')}"


def build_poster_html(event: EventIn, template_id: str = DEFAULT_TEMPLATE_ID) -> str:
    """Fill the template with the event's title, date, and image. Pure and browser-free so it is
    unit-testable. All interpolated values are HTML-escaped (the golden set includes ``&``, quotes,
    emoji, and other markup-significant characters)."""
    template = _load_template(template_id)

    title = html.escape(event.title)
    kicker = html.escape(event.category) if event.category else "Event"

    if event.imageUrl:
        src = html.escape(event.imageUrl, quote=True)
        image_block = f'<img class="poster__img" src="{src}" alt="" />'
    else:
        image_block = ""

    date_display = _format_date(event.eventDate)
    date_block = (
        f'<div class="poster__date">{html.escape(date_display)}</div>' if date_display else ""
    )

    # The hero's base layer is artwork derived from the event, with the host's image (when it
    # loads) layered over it — so no-image, policy-refused, and load-timeout all reveal the
    # artwork without the render lifecycle knowing anything about it.
    artwork_block = build_artwork_svg(event)
    theme_style = f"<style>{build_theme_css(event)}</style>"

    return (
        template.replace("{{IMAGE_BLOCK}}", image_block)
        .replace("{{ARTWORK_BLOCK}}", artwork_block)
        .replace("{{THEME_STYLE}}", theme_style)
        .replace("{{KICKER}}", kicker)
        .replace("{{TITLE}}", title)
        .replace("{{DATE_BLOCK}}", date_block)
    )


# JS run in the page: shrink the title until it fits its bounded region (variable-length copy must
# wrap and not overflow, EV-5), then report page + title layout metrics for the eval assertions.
_MEASURE_JS = """
(minFont) => {
  const title = document.querySelector('.poster__title');
  if (title) {
    let size = parseFloat(getComputedStyle(title).fontSize);
    const fits = () =>
      title.scrollHeight <= title.clientHeight && title.scrollWidth <= title.clientWidth;
    while (size > minFont && !fits()) {
      size -= 2;
      title.style.fontSize = size + 'px';
    }
  }
  const doc = document.documentElement;
  return {
    scrollWidth: doc.scrollWidth,
    scrollHeight: doc.scrollHeight,
    titleClipped: title ? title.scrollHeight > title.clientHeight + 1 : false,
  };
}
"""


# True once the hero image has settled — loaded, failed, or absent. `set_content` with
# `wait_until="domcontentloaded"` returns as soon as the markup parses, which is before any image
# has been fetched, so without this wait the screenshot can catch a still-blank hero (blocker 3).
_IMAGE_SETTLED_JS = """
() => {
  const img = document.querySelector('.poster__img');
  return !img || img.complete;
}
"""

_DROP_IMAGE_JS = """
() => {
  const img = document.querySelector('.poster__img');
  if (img) { img.remove(); }
}
"""


async def _is_allowed_image_url(url: str, settings: Settings) -> bool:
    """Whether the page may fetch ``url``: ``http(s)`` only, and never a private, loopback or
    link-local address (architecture §10 — a caller-supplied URL must not reach an internal
    service or the cloud metadata endpoint). Name resolution is bounded, because it runs inside
    the render's own budget; a resolver that will not answer is not a reachable image."""
    try:
        return await asyncio.wait_for(
            _passes_address_policy(url, settings),
            timeout=settings.brand_voice_fetch_timeout_seconds,
        )
    except TimeoutError:
        return False


def _request_guard(settings: Settings) -> Callable[[Route], Awaitable[None]]:
    """A route handler bounding every request the page makes, on address *and* size.

    The vetted ``imageUrl`` is the only request the poster document issues, but a vetted URL can
    still redirect inward, and the browser would follow it. `brandvoice` re-checks every redirect
    hop for exactly this reason; so does this — which is why the hops are walked here rather than
    handed to the browser, since `continue_` would follow them unchecked.

    The body is then held to ``poster_image_max_bytes``. Without it the hero image is the one
    caller-supplied fetch in the service with no size bound at all: `brand_voice_max_bytes` caps
    the link fetcher, and a request body limit belongs at the proxy, but nothing bounded what the
    renderer would pull down. An oversized or unreachable image is dropped, not fatal — the
    template renders on the event's generated artwork instead (FR-9).
    """

    async def guard(route: Route) -> None:
        url = route.request.url
        for _ in range(_MAX_IMAGE_REDIRECTS + 1):
            if not await _is_allowed_image_url(url, settings):
                break
            try:
                response = await route.fetch(url=url, max_redirects=0)
            except PlaywrightError:
                break
            location = response.headers.get("location")
            if 300 <= response.status < 400 and location:
                url = urljoin(url, location)
                continue
            body = await response.body()
            if len(body) > settings.poster_image_max_bytes:
                break
            await route.fulfill(response=response, body=body)
            return
        await route.abort()

    return guard


async def _settle_image(page: Page, settings: Settings) -> None:
    """Wait for the hero image, bounded, then give up on it rather than on the poster.

    An image that is slow or unreachable is dropped from the page so the render falls back to the
    event's generated artwork — a poster without the host's image, never a failed asset (FR-9)
    and never a half-painted one.
    """
    try:
        await page.wait_for_function(
            _IMAGE_SETTLED_JS, timeout=settings.brand_voice_fetch_timeout_seconds * 1000
        )
    except PlaywrightTimeoutError:
        await page.evaluate(_DROP_IMAGE_JS)


async def _render_page(
    page: Page, html_doc: str, image_url: str | None, settings: Settings
) -> tuple[dict[str, Any], bytes]:
    """Fill one page with the poster document and capture its metrics and PNG."""
    if image_url is not None:
        await page.route("**/*", _request_guard(settings))
    await page.set_content(html_doc, wait_until="domcontentloaded")
    if image_url is not None:
        await _settle_image(page, settings)
    metrics: dict[str, Any] = await page.evaluate(_MEASURE_JS, _TITLE_MIN_FONT)
    png = await page.screenshot(
        clip={"x": 0, "y": 0, "width": POSTER_WIDTH, "height": POSTER_HEIGHT}
    )
    return metrics, png


async def _render_html(
    html_doc: str, template_id: str, image_url: str | None, settings: Settings
) -> RenderResult:
    """Rasterise a filled poster document to a 1080x1350 PNG and capture layout metrics.

    The browser is the process-wide one, so this costs a page rather than a Chromium cold start,
    and the slot bounds how many renders run at once (blocker 3). Each render gets its own page —
    `new_page` puts it in its own context — so concurrent requests share no cookies, storage or
    cache, and the page is closed whether the render succeeded or raised.
    """
    async with browser.render_slot():
        instance = await browser.get_browser()
        page = await instance.new_page(
            viewport={"width": POSTER_WIDTH, "height": POSTER_HEIGHT},
            device_scale_factor=1,
        )
        try:
            metrics, png = await _render_page(page, html_doc, image_url, settings)
        finally:
            await page.close()

    return RenderResult(
        png=png,
        width=POSTER_WIDTH,
        height=POSTER_HEIGHT,
        scroll_width=int(metrics["scrollWidth"]),
        scroll_height=int(metrics["scrollHeight"]),
        title_clipped=bool(metrics["titleClipped"]),
        template_id=template_id,
    )


async def render_poster(
    event: EventIn, template_id: str | None = None, hint: str | None = None
) -> RenderResult:
    """Select a template, fill it, and render it to a PNG (+ layout metrics)."""
    resolved = _resolve_template_id(template_id, hint)
    settings = get_settings()

    image_url = event.imageUrl
    if image_url and not await _is_allowed_image_url(image_url, settings):
        # Rejected by policy: the image is skipped, not fatal — the template renders cleanly with
        # no image block, so the host still gets a poster (FR-8's rule for links, FR-9's for
        # assets). Only the render is affected; `build_poster_html` still carries the host's own
        # URL verbatim for any caller that asks for the markup (EV-8).
        event = event.model_copy(update={"imageUrl": None})
        image_url = None

    document = build_poster_html(event, resolved)
    return await _render_html(document, resolved, image_url, settings)


def _data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


class PosterGenerator:
    asset = "poster"

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> PosterAsset:
        result = await render_poster(event, hint=hint)
        return PosterAsset(
            status="ok",
            imageUrl=_data_url(result.png),
            templateId=result.template_id,
        )
