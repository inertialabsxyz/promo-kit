"""Browser tests for the console's inspect page (``prompts/devtool/README.md`` §1, job 1).

The page is the deliverable, so it is tested the way it is used: a real browser against a real
``create_console_app()``, with the HTTP client dependency replaced by a fake that answers with a
fixed, hand-written kit. No network, no LLM, no running service.

Playwright/Chromium is already a repo dependency driven inside ``make check`` by
``tests/integration/test_poster.py``; if Chromium is missing the browser tests skip with the same
actionable message rather than failing.
"""

from __future__ import annotations

import asyncio
import struct
import threading
import time
import zlib
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from devtool.client import ConsoleResponse
from fastapi import FastAPI
from playwright.sync_api import Page, expect, sync_playwright

from devtool import runs, server

STATIC_DIR = Path(__file__).resolve().parents[2] / "devtool" / "static"

SKIP_REASON = "Chromium not installed — run `uv run playwright install chromium` (make install)"


def _chromium_ready() -> bool:
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            browser.close()
        return True
    except Exception:
        return False


# Only the browser tests need Chromium; the source-level guards below must run regardless.
requires_chromium = pytest.mark.skipif(not _chromium_ready(), reason=SKIP_REASON)

POSTER_WIDTH, POSTER_HEIGHT = 108, 135


def _png(width: int, height: int) -> bytes:
    """A solid magenta PNG of the given size — enough for the page to report its dimensions."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit truecolour
    rows = b"".join(b"\x00" + b"\xff\x00\xff" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


POSTER_DATA_URL = "data:image/png;base64," + b64encode(_png(POSTER_WIDTH, POSTER_HEIGHT)).decode()

INSTAGRAM_ANNOUNCE = "Jazz is back at the Old Mill. #jazz #livemusic"
# 281 characters: one over X's EV-2 limit, which the page must mark.
X_ANNOUNCE = "x" * 281
LANDING_BODY_HTML = "<h1>Jazz Night</h1><p>An intimate evening of live jazz.</p>"
EMAIL_BODY_HTML = "<h1>Jazz Night</h1><p>Doors at 7pm.</p><p><a href='#'>Unsubscribe</a></p>"

# Variants deliberately out of order: the page sorts announce → mid → lastcall.
KIT: dict[str, Any] = {
    "generatedAt": "2026-08-05T10:00:00Z",
    "assets": {
        "social": {
            "status": "ok",
            "variants": [
                {"variant": "lastcall", "platform": "instagram", "text": "Last few tickets!"},
                {"variant": "announce", "platform": "instagram", "text": INSTAGRAM_ANNOUNCE},
                {"variant": "mid", "platform": "instagram", "text": "Two weeks to go."},
                {"variant": "announce", "platform": "x", "text": X_ANNOUNCE},
            ],
            "message": None,
        },
        "poster": {
            "status": "ok",
            "imageUrl": POSTER_DATA_URL,
            "templateId": "default",
            "message": None,
        },
        "landing": {
            "status": "ok",
            "metaTitle": "Jazz Night at the Old Mill",
            "metaDescription": "An intimate evening of live jazz.",
            "bodyHtml": LANDING_BODY_HTML,
            "jsonLd": {"@type": "Event", "name": "Jazz Night at the Old Mill"},
            "message": None,
        },
        "email": {
            "status": "ok",
            "subject": "Jazz Night — Saturday",
            "bodyHtml": EMAIL_BODY_HTML,
            "message": None,
        },
    },
}

REGENERATED_TEXT = "Bring your dancing shoes — jazz at the Old Mill!"

# `POST /promokit/regenerate` returns one asset, not a kit.
REGENERATED_SOCIAL: dict[str, Any] = {
    "status": "ok",
    "variants": [{"variant": "announce", "platform": "instagram", "text": REGENERATED_TEXT}],
    "message": None,
}

POSTER_FAILURE = "poster render timed out after 45.0s"


def kit_with_failed_poster() -> dict[str, Any]:
    kit = deepcopy(KIT)
    kit["assets"]["poster"] = {
        "status": "error",
        "imageUrl": None,
        "templateId": None,
        "message": POSTER_FAILURE,
    }
    return kit


class FakeClient:
    """Answers with fixed bodies and records what the console asked for.

    ``delay`` holds the answer back so the in-flight band is observable; it is 0 everywhere except
    the progress tests, which are the only ones that care what the page does mid-call. ``fails``
    makes the call raise instead of answering, which is how the console itself returns a 500 — the
    one exit path where the page never gets a run record back at all.
    """

    def __init__(self) -> None:
        self.kit: Any = deepcopy(KIT)
        self.regenerated: Any = deepcopy(REGENERATED_SOCIAL)
        self.status_code = 200
        self.delay = 0.0
        self.fails = False
        self.calls: list[tuple[str, dict[str, Any], str]] = []

    async def _answer(self, body: Any) -> ConsoleResponse:
        await asyncio.sleep(self.delay)
        if self.fails:
            raise RuntimeError("the service could not be reached")
        return ConsoleResponse(self.status_code, body, 0.25)

    async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        self.calls.append(("promokit", payload, correlation_id))
        return await self._answer(self.kit)

    async def regenerate(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        self.calls.append(("regenerate", payload, correlation_id))
        return await self._answer(self.regenerated)


@contextmanager
def _serving(app: FastAPI) -> Iterator[str]:
    """Run the console on a loopback port for the browser to talk to."""
    http = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=http.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not http.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert http.started, "the console server did not start"
    try:
        yield f"http://127.0.0.1:{http.servers[0].sockets[0].getsockname()[1]}"
    finally:
        http.should_exit = True
        thread.join(timeout=15)


@pytest.fixture
def fake() -> FakeClient:
    return FakeClient()


@pytest.fixture
def console(fake: FakeClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path)
    monkeypatch.setenv("PROMOKIT_CONSOLE_BASE_URL", "http://127.0.0.1:8000")
    app = server.create_console_app()
    app.dependency_overrides[server.get_client] = lambda: fake
    with _serving(app) as base_url:
        yield base_url


@pytest.fixture
def page() -> Iterator[Page]:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            yield browser.new_page()
        finally:
            browser.close()


def _generate(page: Page, console: str) -> None:
    """Load the page and run the fixed kit through it."""
    page.goto(console)
    page.click("#run")
    page.wait_for_selector("#run-header:not([hidden])")


def _open(page: Page, asset: str) -> None:
    """Select an asset's tab — only the selected asset's pane is on screen."""
    page.click(f"#tab-{asset}")
    page.wait_for_selector(f"#pane-{asset}:not([hidden])")


@requires_chromium
def test_choosing_a_preset_fills_the_form(page: Page, console: str) -> None:
    page.goto(console)
    page.select_option("#preset", "jazz-night-full")

    expect(page.locator("#title")).to_have_value("Jazz Night at the Old Mill")
    expect(page.locator("#venue")).to_have_value("The Old Mill, Riverside Hall")


@requires_chromium
def test_every_asset_reports_its_own_status_on_its_tab(page: Page, console: str) -> None:
    # Tabs put three of the four assets off screen, so the per-asset status has to live somewhere
    # that stays on screen — otherwise a fail-soft error (FR-9) is invisible until it is opened.
    _generate(page, console)

    for asset in ("social", "poster", "landing", "email"):
        expect(page.locator(f"#tab-{asset}")).to_be_visible()
        expect(page.locator(f"#tab-{asset} [data-role='status']")).to_have_text("ok")


@requires_chromium
def test_exactly_one_asset_pane_is_on_screen_and_the_tab_chooses_it(
    page: Page, console: str
) -> None:
    _generate(page, console)

    expect(page.locator("#pane-social")).to_be_visible()
    for asset in ("poster", "landing", "email"):
        expect(page.locator(f"#pane-{asset}")).to_be_hidden()

    _open(page, "landing")

    expect(page.locator("#pane-landing")).to_be_visible()
    expect(page.locator("#tab-landing")).to_have_attribute("aria-selected", "true")
    for asset in ("social", "poster", "email"):
        expect(page.locator(f"#pane-{asset}")).to_be_hidden()
        expect(page.locator(f"#tab-{asset}")).to_have_attribute("aria-selected", "false")


@requires_chromium
def test_run_header_shows_the_correlation_id_and_timings(page: Page, console: str) -> None:
    _generate(page, console)

    expect(page.locator("#run-id")).to_have_text("r-0001")
    expect(page.locator("#correlation-id")).to_have_text("console-r-0001")
    expect(page.locator("#status-code")).to_have_text("200")
    expect(page.locator("#duration")).to_have_text("0.25s")


@requires_chromium
def test_social_variants_are_grouped_and_ordered_announce_mid_lastcall(
    page: Page, console: str
) -> None:
    _generate(page, console)

    order = page.locator("#pane-social [data-platform='instagram'] .variant-name")
    assert order.all_text_contents() == ["announce", "mid", "lastcall"]


@requires_chromium
def test_each_caption_is_counted_against_its_own_platform_limit(page: Page, console: str) -> None:
    _generate(page, console)

    instagram = page.locator(
        "#pane-social .variant[data-platform='instagram'][data-variant='announce'] "
        "[data-count='chars']"
    )
    expect(instagram).to_have_text(f"{len(INSTAGRAM_ANNOUNCE)}/2200 chars")
    assert instagram.get_attribute("data-over") is None

    # 281 against X's 280: the over-limit marking is what an EV-2 breach looks like on the page.
    over = page.locator(
        "#pane-social .variant[data-platform='x'][data-variant='announce'] [data-count='chars']"
    )
    expect(over).to_have_text("281/280 chars")
    assert over.get_attribute("data-over") == "true"
    assert "over" in (over.get_attribute("class") or "")


@requires_chromium
def test_poster_pane_shows_the_png_and_the_size_it_rendered_at(page: Page, console: str) -> None:
    _generate(page, console)
    _open(page, "poster")

    image = page.locator("#pane-poster img.poster-image")
    source = image.get_attribute("src") or ""
    assert source.startswith("data:image/png;base64,")

    expect(page.locator("#pane-poster [data-role='dimensions']")).to_have_text(
        f"{POSTER_WIDTH}×{POSTER_HEIGHT}px"
    )
    expect(page.locator("#pane-poster .template")).to_have_text("template default")


@requires_chromium
def test_a_failed_asset_is_opened_and_shows_why(page: Page, console: str, fake: FakeClient) -> None:
    # EV-7 fail-soft, seen from the UI: one asset errors, the other three still arrive, and the
    # failure never collapses out of the layout. With tabs that means the failure is what the page
    # opens on — it must not sit behind a tab nobody clicked.
    fake.kit = kit_with_failed_poster()

    _generate(page, console)

    expect(page.locator("#pane-poster")).to_be_visible()
    expect(page.locator("#tab-poster")).to_have_class("tab failed")
    expect(page.locator("#tab-poster [data-role='status']")).to_have_text("error")
    expect(page.locator("#pane-poster [data-role='message']")).to_have_text(POSTER_FAILURE)
    for asset in ("social", "landing", "email"):
        expect(page.locator(f"#tab-{asset} [data-role='status']")).to_have_text("ok")


@requires_chromium
def test_a_long_unbroken_failure_message_stays_inside_its_pane(
    page: Page, console: str, fake: FakeClient
) -> None:
    # Regression: a generator's message is often a path or a key with no spaces in it, and one
    # long token used to paint straight out of the pane and widen the whole page.
    kit = deepcopy(KIT)
    kit["assets"]["email"] = {
        "status": "error",
        "message": "no cassette for this request at tests/eval/cassettes/email/"
        + "5d263e517661b9694aa265caef97146fb200cd28339602b12b7b4089b0caa90a.json",
    }
    fake.kit = kit

    _generate(page, console)

    assert not page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    ), "a long message widened the page"


@requires_chromium
@pytest.mark.parametrize("width", [320, 375, 700])
def test_the_asset_tabs_stack_rather_than_widening_a_narrow_page(
    page: Page, console: str, width: int
) -> None:
    # Regression: the tab strip and the social pane's platform columns each carried a hard minimum
    # width, and a grid track that cannot shrink pushes its way out through the layout — the page
    # grew a horizontal scrollbar below ~410px instead of stacking (styles.css narrow-screen rule).
    page.set_viewport_size({"width": width, "height": 800})

    _generate(page, console)

    assert not page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    ), f"the asset tabs widened the page at {width}px"


@requires_chromium
def test_regenerating_one_asset_posts_the_hint_and_replaces_only_that_pane(
    page: Page, console: str, fake: FakeClient
) -> None:
    _generate(page, console)
    # `text_content`, not `inner_text`: the email pane is behind its tab, and the point of the
    # assertion is that a social regeneration left it untouched, not that it is on screen.
    email_before = page.locator("#pane-email [data-role='body']").text_content()

    page.fill("#pane-social [data-role='hint']", "much more playful")
    page.click("#pane-social [data-role='regen-button']")

    expect(page.locator("#pane-social .variant-text").first).to_have_text(REGENERATED_TEXT)

    regenerations = [call for call in fake.calls if call[0] == "regenerate"]
    assert len(regenerations) == 1
    payload = regenerations[0][1]
    assert payload["asset"] == "social"
    assert payload["options"]["tweakHint"] == "much more playful"

    assert page.locator("#pane-email [data-role='body']").text_content() == email_before
    expect(page.locator("#pane-poster img.poster-image")).to_have_count(1)
    # The steering run is a run of its own, so it joins the history with its own correlation id.
    expect(page.locator("#history-list .history-button").first).to_contain_text("r-0002")
    expect(page.locator("#correlation-id")).to_have_text("console-r-0002")


@requires_chromium
@pytest.mark.parametrize("pane", ["landing", "email"])
def test_generated_html_renders_only_in_a_script_free_sandboxed_iframe(
    page: Page, console: str, pane: str
) -> None:
    _generate(page, console)

    frame = page.locator(f"#pane-{pane} iframe.rendered-html")
    expect(frame).to_have_count(1)
    sandbox = frame.get_attribute("sandbox")
    assert sandbox is not None, "generated HTML must be sandboxed"
    assert "allow-scripts" not in sandbox
    assert frame.get_attribute("srcdoc")

    # The markup never entered this document — it would have brought an <h1> with it.
    expect(page.locator(f"#pane-{pane} h1")).to_have_count(0)


@requires_chromium
def test_the_raw_source_toggle_shows_the_markup_as_text(page: Page, console: str) -> None:
    _generate(page, console)
    _open(page, "email")

    page.click("#pane-email .html-block .toggle")

    raw = page.locator("#pane-email .raw-source")
    expect(raw).to_be_visible()
    assert raw.inner_text() == EMAIL_BODY_HTML
    expect(page.locator("#pane-email iframe.rendered-html")).to_be_hidden()


@requires_chromium
def test_landing_json_ld_is_pretty_printed(page: Page, console: str) -> None:
    _generate(page, console)
    _open(page, "landing")

    printed = page.locator("#pane-landing .json-ld").inner_text()
    assert '"@type": "Event"' in printed
    assert "\n" in printed


@requires_chromium
def test_a_validation_error_is_shown_with_its_details(
    page: Page, console: str, fake: FakeClient
) -> None:
    fake.status_code = 400
    fake.kit = {
        "error": "validation_error",
        "details": [{"loc": ["body", "event", "title"], "msg": "Field required"}],
    }

    _generate(page, console)

    alert = page.locator("#alert")
    expect(alert).to_be_visible()
    expect(alert).to_contain_text("400 validation_error")
    expect(alert).to_contain_text("body.event.title — Field required")
    expect(page.locator("#status-code")).to_have_text("400")
    # A call that lands badly still lands: the band must not be left running over a dead run.
    expect(page.locator("#progress")).to_be_hidden()
    expect(page.locator("#run")).to_be_enabled()


@requires_chromium
def test_a_401_says_the_key_is_missing_or_wrong(page: Page, console: str, fake: FakeClient) -> None:
    fake.status_code = 401
    fake.kit = {"detail": "invalid API key"}

    _generate(page, console)

    expect(page.locator("#alert")).to_contain_text("PROMOKIT_API_KEY")


@requires_chromium
def test_the_in_flight_band_times_the_call_and_clears_when_it_lands(
    page: Page, console: str, fake: FakeClient
) -> None:
    fake.delay = 1.5

    page.goto(console)
    page.click("#run")

    expect(page.locator("#progress")).to_be_visible()
    expect(page.locator("#progress-label")).to_have_text("generating the kit")
    expect(page.locator("#progress-note")).to_contain_text("21s typical")
    # A second run cannot be stacked on the first — the panes can only show one.
    expect(page.locator("#run")).to_be_disabled()
    expect(page.locator("#pane-social [data-role='regen-button']")).to_be_disabled()

    # The elapsed clock is the honest number on the band, so assert it actually advances.
    first = page.locator("#progress-elapsed").inner_text()
    page.wait_for_timeout(500)
    assert page.locator("#progress-elapsed").inner_text() != first

    page.wait_for_selector("#run-header:not([hidden])")
    expect(page.locator("#progress")).to_be_hidden()
    expect(page.locator("#run")).to_be_enabled()


@requires_chromium
def test_the_band_names_the_asset_being_regenerated(
    page: Page, console: str, fake: FakeClient
) -> None:
    _generate(page, console)
    fake.delay = 1.0

    page.click("#pane-social [data-role='regen-button']")

    expect(page.locator("#progress-label")).to_have_text("regenerating social")
    expect(page.locator("#progress-fill")).to_be_visible()


@requires_chromium
def test_a_run_past_its_typical_duration_says_so_rather_than_stalling_at_full(
    page: Page, console: str, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The bar is a projection, not progress. Once it is exhausted it must admit that instead of
    # sitting at 100% looking like a finished run.
    monkeypatch.setattr(server, "TYPICAL_SECONDS", {"kit": 0.1})
    fake.delay = 2.0

    page.goto(console)
    page.click("#run")

    expect(page.locator("#progress")).to_have_attribute("data-state", "slow")
    expect(page.locator("#progress-note")).to_contain_text("longer than the usual")


@requires_chromium
def test_a_run_past_the_service_budget_says_it_should_already_have_failed_soft(
    page: Page, console: str, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "TYPICAL_SECONDS", {"kit": 0.1})
    monkeypatch.setattr(server, "ASSET_TIMEOUT_SECONDS", 0.3)
    fake.delay = 2.0

    page.goto(console)
    page.click("#run")

    expect(page.locator("#progress")).to_have_attribute("data-state", "overdue")
    expect(page.locator("#progress-note")).to_contain_text("0.3s per-asset budget")


@requires_chromium
def test_the_band_clears_when_the_call_fails_outright(
    page: Page, console: str, fake: FakeClient
) -> None:
    # The call never returns a record at all — it raises, the console answers 500, and the page
    # throws. The band must come down on that path too, or the page is stuck showing a dead run.
    fake.fails = True

    page.goto(console)
    page.click("#run")

    expect(page.locator("#alert")).to_contain_text("could not reach the promo-kit service")
    expect(page.locator("#progress")).to_be_hidden()
    expect(page.locator("#run")).to_be_enabled()
    expect(page.locator("#pane-social [data-role='regen-button']")).to_be_enabled()


@requires_chromium
def test_the_band_still_times_a_run_with_no_typical_duration_to_project_against(
    page: Page, console: str, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # /api/config never arriving leaves the page with no durations, which is the one case where
    # the bar has nothing to project against. The elapsed clock is the honest number and must keep
    # running, and the band must still clear when the call lands.
    monkeypatch.setattr(server, "TYPICAL_SECONDS", {})
    fake.delay = 1.0

    page.goto(console)
    page.click("#run")

    expect(page.locator("#progress")).to_have_attribute("data-state", "unknown")
    expect(page.locator("#progress-note")).to_have_text("")
    first = page.locator("#progress-elapsed").inner_text()
    page.wait_for_timeout(400)
    assert page.locator("#progress-elapsed").inner_text() != first

    page.wait_for_selector("#run-header:not([hidden])")
    expect(page.locator("#progress")).to_be_hidden()
    expect(page.locator("#run")).to_be_enabled()


@requires_chromium
def test_a_previous_run_reloads_into_the_panes(page: Page, console: str) -> None:
    _generate(page, console)
    page.fill("#pane-social [data-role='hint']", "warmer")
    page.click("#pane-social [data-role='regen-button']")
    expect(page.locator("#correlation-id")).to_have_text("console-r-0002")

    page.click("#history-list .history-button[data-run-id='r-0001']")

    expect(page.locator("#correlation-id")).to_have_text("console-r-0001")
    expect(page.locator("#pane-social [data-platform='x'] .variant-text")).to_have_text(X_ANNOUNCE)


@requires_chromium
def test_reloading_a_steering_run_opens_the_asset_it_re_rolled(page: Page, console: str) -> None:
    # A regenerate run carries one asset, so reloading it has to open that asset's tab — otherwise
    # the run header changes and the pane the developer is looking at does not.
    _generate(page, console)
    page.fill("#pane-social [data-role='hint']", "warmer")
    page.click("#pane-social [data-role='regen-button']")
    expect(page.locator("#correlation-id")).to_have_text("console-r-0002")
    _open(page, "email")

    page.click("#history-list .history-button[data-run-id='r-0002']")

    expect(page.locator("#pane-social")).to_be_visible()
    expect(page.locator("#pane-social .variant-text").first).to_have_text(REGENERATED_TEXT)


def test_the_page_never_assigns_markup_into_the_document() -> None:
    # The security rule from the shared conventions, in enforceable form: every value from the API
    # is rendered via textContent or a sandboxed iframe.
    # Every page and script, also in a subdirectory. The font is binary and has no script.
    sources = [p for p in sorted(STATIC_DIR.rglob("*")) if p.suffix in {".html", ".js", ".css"}]
    assert {"index.html", "compare.html", "login.html", "app.js", "compare.js", "login.js"} <= {
        p.name for p in sources
    }
    for path in sources:
        assert "innerHTML" not in path.read_text(encoding="utf-8"), f"{path.name} assigns markup"
