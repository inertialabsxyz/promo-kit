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

    # `data-status` keeps the value of the API. What a person reads is the mark with the name
    # "Ready" — a screen reader says the word, so the colour is not the only sign.
    for asset in ("social", "poster", "landing", "email"):
        expect(page.locator(f"#tab-{asset}")).to_be_visible()
        status = page.locator(f"#tab-{asset} [data-role='status']")
        expect(status).to_have_attribute("data-status", "ok")
        expect(status).to_have_attribute("aria-label", "Ready")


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
    expect(page.locator("#duration")).to_have_text("Made in 0.3 seconds")


@requires_chromium
def test_the_run_id_and_the_correlation_id_are_in_closed_technical_details(
    page: Page, console: str
) -> None:
    # Issue 38: the IDs are for a fault report, not for the tester. They are not removed: a
    # builder opens "Technical details" at the end of the result and reads them there.
    _generate(page, console)

    details = page.locator("#technical")
    expect(details.locator("summary")).to_have_text("Technical details")
    assert details.get_attribute("open") is None
    for hidden in ("#run-id", "#correlation-id", "#status-code", "#base-url"):
        expect(page.locator(hidden)).to_be_hidden()

    details.locator("summary").click()

    expect(page.locator("#run-id")).to_be_visible()
    expect(page.locator("#correlation-id")).to_be_visible()
    expect(page.locator("#base-url")).to_have_text("http://127.0.0.1:8000")


@requires_chromium
def test_social_variants_are_grouped_and_ordered_announce_mid_lastcall(
    page: Page, console: str
) -> None:
    _generate(page, console)

    order = page.locator("#pane-social [data-platform='instagram'] .variant-name")
    assert order.all_text_contents() == ["Announcement", "Reminder", "Last call"]
    # The names of the API stay on the elements, for the code and for the tests.
    variants = page.locator("#pane-social [data-platform='instagram'] .variant")
    assert [v.get_attribute("data-variant") for v in variants.all()] == [
        "announce",
        "mid",
        "lastcall",
    ]
    expect(page.locator("#pane-social [data-platform='instagram'] .platform-name")).to_have_text(
        "Instagram"
    )


@requires_chromium
def test_each_caption_is_counted_against_its_own_platform_limit(page: Page, console: str) -> None:
    _generate(page, console)

    instagram = page.locator(
        "#pane-social .variant[data-platform='instagram'][data-variant='announce'] "
        "[data-count='chars']"
    )
    expect(instagram).to_have_text(f"{len(INSTAGRAM_ANNOUNCE)} of 2,200 characters")
    assert instagram.get_attribute("data-over") is None

    # 281 against X's 280: the over-limit marking is what an EV-2 breach looks like on the page.
    over = page.locator(
        "#pane-social .variant[data-platform='x'][data-variant='announce'] [data-count='chars']"
    )
    expect(over).to_have_text("281 of 280 characters. Too long.")
    assert over.get_attribute("data-over") == "true"
    assert "over" in (over.get_attribute("class") or "")


@requires_chromium
@pytest.mark.parametrize(
    ("length", "text", "too_long"),
    [
        (279, "279 of 280 characters", False),
        (280, "280 of 280 characters", False),
        (281, "281 of 280 characters. Too long.", True),
    ],
)
def test_the_character_count_shows_the_limit_and_says_too_long_only_over_it(
    page: Page, console: str, fake: FakeClient, length: int, text: str, too_long: bool
) -> None:
    # Issue 38: the count shows the limit, and it says "Too long" in words when the post is over
    # the limit. A post that is exactly at the limit is permitted (EV-2), thus it is not marked.
    kit = deepcopy(KIT)
    kit["assets"]["social"]["variants"] = [
        {"variant": "announce", "platform": "x", "text": "x" * length}
    ]
    fake.kit = kit

    _generate(page, console)

    count = page.locator("#pane-social .variant[data-platform='x'] [data-count='chars']")
    expect(count).to_have_text(text)
    assert (count.get_attribute("data-over") == "true") is too_long
    classes = (count.get_attribute("class") or "").split()
    # The colour comes with the words: the danger label over the limit, the success label if not.
    assert ("bad" in classes) is too_long
    assert ("ok" in classes) is not too_long


@requires_chromium
def test_poster_pane_shows_the_png_and_the_size_it_rendered_at(page: Page, console: str) -> None:
    _generate(page, console)
    _open(page, "poster")

    image = page.locator("#pane-poster img.poster-image")
    source = image.get_attribute("src") or ""
    assert source.startswith("data:image/png;base64,")

    expect(page.locator("#pane-poster [data-role='dimensions']")).to_have_text(
        f"{POSTER_WIDTH} × {POSTER_HEIGHT} pixels"
    )
    # The ID of the template is for a builder, thus it is in the closed "Technical details" of
    # the pane, after the image.
    expect(page.locator("#pane-poster .template")).to_be_hidden()
    page.click("#pane-poster details.tech summary")
    expect(page.locator("#pane-poster .template")).to_be_visible()
    expect(page.locator("#pane-poster .template")).to_have_text("Template: default")


@requires_chromium
def test_a_failed_asset_is_opened_and_shows_why(page: Page, console: str, fake: FakeClient) -> None:
    # EV-7 fail-soft, seen from the UI: one asset errors, the other three still arrive, and the
    # failure never collapses out of the layout. With tabs that means the failure is what the page
    # opens on — it must not sit behind a tab nobody clicked.
    fake.kit = kit_with_failed_poster()

    _generate(page, console)

    expect(page.locator("#pane-poster")).to_be_visible()
    expect(page.locator("#tab-poster")).to_have_class("tab failed")
    # Issue 38: the tab says "Failed" in words. The colour is not the only sign.
    expect(page.locator("#tab-poster [data-role='status']")).to_have_text("Failed")
    expect(page.locator("#tab-poster [data-role='status']")).to_have_attribute(
        "data-status", "error"
    )
    expect(page.locator("#pane-poster [data-role='notice-title']")).to_contain_text(
        "The poster was not made."
    )
    expect(page.locator("#pane-poster [data-role='message']")).to_have_text(POSTER_FAILURE)
    for asset in ("social", "landing", "email"):
        expect(page.locator(f"#tab-{asset} [data-role='status']")).to_have_attribute(
            "data-status", "ok"
        )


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
    # Raw JSON is for a builder, thus it is in the closed "Technical details" of the pane.
    expect(page.locator("#pane-landing .json-ld")).to_be_hidden()
    page.click("#pane-landing details.tech summary")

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
    # The tester reads the label of the field as the form shows it. The status code and the
    # location in the request are in "Technical details" of the message.
    expect(alert).to_contain_text("Event name: Field required")
    expect(alert.locator("details.tech")).to_contain_text("400 validation_error")
    expect(alert.locator("details.tech")).to_contain_text('"title"')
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
    expect(page.locator("#progress-label")).to_have_text("The drafts are being made.")
    expect(page.locator("#progress-note")).to_contain_text("usually takes about 21 seconds")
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

    expect(page.locator("#progress-label")).to_have_text("The social posts are being made again.")
    # The band shows the elapsed time. It has no bar: the console does not know a percentage.
    expect(page.locator("#progress-elapsed")).to_be_visible()
    expect(page.locator("#progress [role='progressbar']")).to_have_count(0)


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
    expect(page.locator("#progress-note")).to_contain_text("stops a draft after 0.3 seconds")


@requires_chromium
def test_the_band_clears_when_the_call_fails_outright(
    page: Page, console: str, fake: FakeClient
) -> None:
    # The call never returns a record at all — it raises, the console answers 500, and the page
    # throws. The band must come down on that path too, or the page is stuck showing a dead run.
    fake.fails = True

    page.goto(console)
    page.click("#run")

    expect(page.locator("#alert")).to_contain_text("could not reach the service")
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


# --- the Harbour design: words for people, the shell, the theme (issue 38) ----------------------

# The label that a person reads, for each field. The key is the `id` of the control, which is
# the name of the field in the API of the service.
FIELD_LABELS = {
    "preset": "Start from an example",
    "title": "Event name",
    "description": "Description",
    "eventDate": "Date and time (optional)",
    "venue": "Venue (optional)",
    "price": "Price (optional)",
    "category": "Category (optional)",
    "imageUrl": "Image (optional)",
    "brandVoiceExamples": "Examples of your style (optional)",
}

REGENERATE_BUTTONS = {
    "social": "Make the social posts again",
    "poster": "Make the poster again",
    "landing": "Make the web page again",
    "email": "Make the email again",
}


@requires_chromium
def test_each_field_has_a_label_in_words_for_people_above_it(page: Page, console: str) -> None:
    page.goto(console)

    for field, label in FIELD_LABELS.items():
        expect(page.locator(f"label[for='{field}']")).to_have_text(label)
        # The label is above the control, and the control has no placeholder in its place.
        above = page.evaluate(
            """(id) => document.querySelector(`label[for='${id}']`).getBoundingClientRect().bottom
                 <= document.getElementById(id).getBoundingClientRect().top""",
            field,
        )
        assert above, field
        assert page.locator(f"#{field}").get_attribute("placeholder") is None, field

    expect(page.locator("#event-form legend")).to_have_text("Write posts for")
    assert page.locator("#event-form .checks label").all_inner_texts() == ["Instagram", "X"]
    expect(page.locator("#run")).to_have_text("Make the promo kit")

    # No label is the name of an API field.
    labels = " ".join(page.locator("#event-form label, #event-form legend").all_inner_texts())
    for api_name in ("imageUrl", "eventDate", "brandVoiceExamples", "platforms", "preset"):
        assert api_name not in labels


@requires_chromium
def test_the_form_and_the_result_have_a_number_and_a_heading(page: Page, console: str) -> None:
    page.goto(console)

    expect(page.locator("h1")).to_have_text("Make a promo kit")
    expect(page.locator("#event-form h2")).to_have_text("1. The event")
    expect(page.locator("#result-heading")).to_have_text("2. The result")
    assert page.locator("[role='tab'] .tab-name").all_inner_texts() == [
        "Social posts",
        "Poster",
        "Web page",
        "Email",
    ]


@requires_chromium
def test_the_request_still_uses_the_field_names_of_the_api(
    page: Page, console: str, fake: FakeClient
) -> None:
    # Only the labels changed. What the console sends to the service is the wire shape, with the
    # names that `POST /promokit` and `POST /promokit/regenerate` accept.
    page.goto(console)
    page.select_option("#preset", "jazz-night-full")
    page.fill("#brandVoiceExamples", "Doors at seven.\nBring a friend.")
    page.uncheck("input[name='platform'][value='x']")
    page.click("#run")
    page.wait_for_selector("#run-header:not([hidden])")
    _open(page, "email")
    page.fill("#pane-email [data-role='hint']", "shorter")
    page.click("#pane-email [data-role='regen-button']")
    expect(page.locator("#correlation-id")).to_have_text("console-r-0002")

    (_, kit_payload, _), (_, regen_payload, _) = fake.calls
    assert set(kit_payload) == {"event", "options"}
    assert set(kit_payload["event"]) == {
        "title",
        "description",
        "imageUrl",
        "category",
        "eventDate",
        "venue",
        "price",
    }
    assert kit_payload["event"]["eventDate"] == "2026-08-01T19:00:00+01:00"
    assert kit_payload["options"] == {
        "platforms": ["instagram"],
        "brandVoiceExamples": ["Doors at seven.", "Bring a friend."],
    }
    assert set(regen_payload) == {"asset", "event", "options"}
    assert regen_payload["asset"] == "email"
    assert regen_payload["options"]["tweakHint"] == "shorter"


@requires_chromium
def test_the_steering_hint_and_regenerate_have_words_for_people(page: Page, console: str) -> None:
    _generate(page, console)

    for asset, words in REGENERATE_BUTTONS.items():
        _open(page, asset)
        expect(page.locator(f"label[for='hint-{asset}']")).to_have_text(
            "What must change? (optional)"
        )
        expect(page.locator(f"label[for='hint-{asset}']")).to_be_visible()
        expect(page.locator(f"#pane-{asset} [data-role='regen-button']")).to_have_text(words)
        assert page.locator(f"#hint-{asset}").get_attribute("placeholder") is None

    visible = page.locator("main").inner_text().lower()
    assert "steering hint" not in visible
    assert "regenerate" not in visible


@requires_chromium
def test_the_arrow_keys_move_between_the_tabs(page: Page, console: str) -> None:
    # Guidelines, "Accessibility": tabs keep the focus in the correct place. One tab is a stop of
    # the Tab key, and the arrow keys move to the others.
    _generate(page, console)

    page.focus("#tab-social")
    page.keyboard.press("ArrowRight")

    expect(page.locator("#tab-poster")).to_be_focused()
    expect(page.locator("#tab-poster")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#pane-poster")).to_be_visible()
    expect(page.locator("#tab-social")).to_have_attribute("tabindex", "-1")

    page.keyboard.press("End")
    expect(page.locator("#tab-email")).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#tab-social")).to_be_focused()
    expect(page.locator("#pane-social")).to_be_visible()


@requires_chromium
def test_the_shell_shows_the_name_the_navigation_and_the_tester(page: Page, console: str) -> None:
    page.goto(console)

    expect(page.locator("header.nav .brand-name")).to_have_text("Promo-kit")
    links = page.locator("header.nav nav a")
    assert links.all_inner_texts() == ["Make a promo kit", "Compare and vote", "Earlier results"]
    expect(links.nth(0)).to_have_attribute("aria-current", "page")
    expect(page.locator("#tester")).to_contain_text("Tester")
    expect(page.locator("#who")).not_to_have_text("…")
    # On your own computer there is no login, thus there is nothing to sign out of.
    expect(page.locator("#session")).to_be_hidden()


@requires_chromium
def test_an_earlier_result_says_what_it_is_in_words(page: Page, console: str) -> None:
    _generate(page, console)
    page.click("#pane-social [data-role='regen-button']")
    expect(page.locator("#correlation-id")).to_have_text("console-r-0002")

    rows = page.locator("#history-list .history-button")
    expect(rows.nth(0)).to_contain_text("Social posts made again")
    expect(rows.nth(0)).to_contain_text("Today, ")
    expect(rows.nth(1)).to_contain_text("Promo kit")
    expect(page.locator("#history-empty")).to_be_hidden()


@requires_chromium
@pytest.mark.parametrize(
    ("scheme", "background", "text"),
    [
        ("light", "rgb(243, 246, 245)", "rgb(20, 35, 31)"),
        ("dark", "rgb(13, 21, 20)", "rgb(228, 238, 236)"),
    ],
)
def test_the_theme_follows_the_device_and_uses_the_harbour_tokens(
    page: Page, console: str, scheme: str, background: str, text: str
) -> None:
    # No switch and nothing stored: the only input is `prefers-color-scheme`. The colours are
    # `--bg` and `--text` of the token file, in the theme that the device asks for.
    page.emulate_media(color_scheme=scheme)  # type: ignore[arg-type]
    page.goto(console)

    styles = page.evaluate(
        """() => {
            const root = getComputedStyle(document.documentElement);
            return [root.backgroundColor, root.color, root.fontFamily, root.fontSize];
        }"""
    )
    assert styles[0] == background
    assert styles[1] == text
    assert styles[2].startswith("Inter")
    assert styles[3] == "16px"
    expect(page.locator("button, a, select, input").filter(has_text="theme")).to_have_count(0)


@requires_chromium
def test_inter_loads_from_the_console_and_from_no_other_host(page: Page, console: str) -> None:
    requested: list[str] = []
    page.on("request", lambda request: requested.append(request.url))

    page.goto(console)
    page.wait_for_function("document.fonts.status === 'loaded'")

    assert page.evaluate("document.fonts.check('16px Inter')")
    assert f"{console}/static/harbour/fonts/inter-latin-wght-normal.woff2" in requested
    assert all(url.startswith(console) for url in requested), requested


@requires_chromium
def test_generated_content_is_not_themed(page: Page, console: str) -> None:
    # An email and a web page show as the recipient sees them: on white, also in the dark theme.
    page.emulate_media(color_scheme="dark")
    _generate(page, console)
    _open(page, "email")

    frame = page.locator("#pane-email iframe.rendered-html")
    assert frame.evaluate("(node) => getComputedStyle(node).backgroundColor") == (
        "rgb(255, 255, 255)"
    )
    assert frame.evaluate("(node) => getComputedStyle(node).colorScheme") == "light"


@requires_chromium
def test_the_empty_console_fits_a_320_px_screen_and_shows_the_result_after_the_event(
    page: Page, console: str
) -> None:
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto(console)
    expect(page.locator("#who")).not_to_have_text("…")

    assert not page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    ), "the empty console is wider than a 320 px screen"
    # One column: the event, then the result, then the earlier results.
    tops = [
        page.locator(selector).bounding_box()
        for selector in ("#event-form", "#result-heading", "#earlier-results")
    ]
    assert all(box is not None for box in tops)
    ys = [box["y"] for box in tops if box is not None]
    assert ys == sorted(ys)


@requires_chromium
def test_a_control_is_44_px_high_and_the_focus_ring_is_3_px(page: Page, console: str) -> None:
    page.goto(console)

    for selector in ("#run", "#title", "#preset", "#pane-social [data-role='regen-button']"):
        box = page.locator(selector).bounding_box()
        assert box is not None and box["height"] >= 44, selector

    page.focus("#title")
    page.keyboard.press("Tab")  # the keyboard, so that `:focus-visible` applies
    outline = page.evaluate(
        """() => {
            const style = getComputedStyle(document.activeElement);
            return [style.outlineStyle, style.outlineWidth, style.outlineColor];
        }"""
    )
    assert outline == ["solid", "3px", "rgb(15, 118, 110)"]
