"""Browser tests for the compare page (``prompts/devtool/README.md`` §1, job 2).

The page is the deliverable, so it is tested the way it is used: a real browser against a real
``create_console_app()`` over a seeded run store and the committed Layer 2 baseline. No network, no
LLM, no running service.

Playwright/Chromium is already a repo dependency driven inside ``make check``; if Chromium is
missing the browser tests skip with the same actionable message the inspect page's tests use.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from devtool.models import RunRecord, presentation_swapped
from fastapi import FastAPI
from playwright.sync_api import Page, expect, sync_playwright

from devtool import labels, pairs, runs, server

SKIP_REASON = "Chromium not installed — run `uv run playwright install chromium` (make install)"


def _chromium_ready() -> bool:
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            browser.close()
        return True
    except Exception:
        return False


requires_chromium = pytest.mark.skipif(not _chromium_ready(), reason=SKIP_REASON)

EVENT_ID = "jazz-night-full"
EVENT = {"title": "Jazz Night at the Old Mill", "description": "An intimate evening of live jazz."}

EMAIL_BODY_HTML = "<h1>Jazz Night</h1><p>Doors at 7pm.</p><p><a href='#'>Unsubscribe</a></p>"
SOCIAL_TEXT = "Jazz is back at the Old Mill. Book now. #jazz"


def _kit(social_text: str = SOCIAL_TEXT, email_subject: str = "Jazz Night — Saturday") -> Any:
    return {
        "generatedAt": "2026-08-05T10:00:00Z",
        "assets": {
            "social": {
                "status": "ok",
                "variants": [{"variant": "announce", "platform": "instagram", "text": social_text}],
                "message": None,
            },
            "poster": {"status": "ok", "imageUrl": None, "templateId": "default", "message": None},
            "landing": {"status": "ok", "bodyHtml": "<p>Live jazz.</p>", "message": None},
            "email": {
                "status": "ok",
                "subject": email_subject,
                "bodyHtml": EMAIL_BODY_HTML,
                "message": None,
            },
        },
    }


def _record(run_id: str, response: Any) -> RunRecord:
    return RunRecord(
        run_id=run_id,
        correlation_id=f"console-{run_id}",
        created_at="2026-08-05T10:00:00+00:00",
        event_id=EVENT_ID,
        event=dict(EVENT),
        options={},
        asset=None,
        hint=None,
        status_code=200,
        duration_seconds=0.5,
        response=response,
    )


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
def label_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path / "runs")
    path = tmp_path / "labels" / "labels.jsonl"
    monkeypatch.setattr(labels, "LABELS_PATH", path)
    monkeypatch.setenv("PROMOKIT_CONSOLE_LABELLER", "andy")
    return path


@pytest.fixture
def seeded(label_file: Path) -> RunRecord:
    record = _record("r-0001", _kit())
    runs.save(record)
    return record


@pytest.fixture
def console(label_file: Path) -> Iterator[str]:
    with _serving(server.create_console_app()) as base_url:
        yield base_url


@pytest.fixture
def page() -> Iterator[Page]:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            yield browser.new_page()
        finally:
            browser.close()


def _open(page: Page, console: str, query: str = "run_id=r-0001") -> None:
    page.goto(f"{console}/compare?{query}")
    page.wait_for_selector("#candidates:not([hidden])")


# What the page calls each judged asset. The key is the name in the API and in the stored label.
ASSET_WORDS = {"social": "Social posts", "email": "Email"}


def _show(page: Page, asset: str) -> None:
    """Bring a particular asset's pair up — the page opens on whichever is first."""
    page.click(f"#pair-list .history-button:has-text('{ASSET_WORDS[asset]}')")
    expect(page.locator("#pair-asset")).to_have_text(ASSET_WORDS[asset])


@requires_chromium
def test_both_candidates_render_under_neutral_headings(
    page: Page, console: str, seeded: RunRecord
) -> None:
    # Never "new"/"baseline" and never "A"/"B": a heading that named the side under test would tell
    # the human which one to be loyal to.
    _open(page, console)

    expect(page.locator("#candidate-first h2")).to_have_text("Left")
    expect(page.locator("#candidate-second h2")).to_have_text("Right")
    assert page.locator("#candidate-first [data-role='body']").inner_text().strip()
    assert page.locator("#candidate-second [data-role='body']").inner_text().strip()


@requires_chromium
def test_the_two_sides_are_shown_in_the_server_s_order(
    page: Page, console: str, seeded: RunRecord
) -> None:
    _open(page, console)
    _show(page, "social")
    [pair] = [p for p in pairs.build_pairs(seeded) if p.asset == "social"]

    first = page.locator("#candidate-first [data-role='body']").inner_text()
    expected = pair.candidate_b if presentation_swapped(pair.comparison_id) else pair.candidate_a
    assert first.strip().startswith(expected.strip()[:40])


@requires_chromium
def test_the_rubric_the_judge_uses_is_on_the_page(
    page: Page, console: str, seeded: RunRecord
) -> None:
    # The human must answer the same question the judge answers, or the agreement rate compares two
    # different questions.
    _open(page, console)

    rubric = page.locator("#rubric")
    expect(rubric).to_be_visible()
    expect(rubric).to_contain_text("Call to action")
    expect(rubric).to_contain_text("No generic filler")


@requires_chromium
def test_choosing_left_posts_a_position_and_records_a_label(
    page: Page, console: str, seeded: RunRecord, label_file: Path
) -> None:
    posted: list[dict[str, Any]] = []
    page.on(
        "request",
        lambda request: (
            posted.append(json.loads(request.post_data or "{}"))
            if request.method == "POST" and request.url.endswith("/api/labels")
            else None
        ),
    )

    _open(page, console)
    _show(page, "social")
    page.fill("#reason", "the hook lands sooner")
    page.click("#choose-first")
    expect(page.locator("#pair-asset")).to_have_text("Email")

    assert posted[0]["winner_position"] == "first"
    assert "candidate_a" not in posted[0]
    stored = labels.load_all()
    assert len(stored) == 1
    assert stored[0].asset == "social"
    assert stored[0].reason == "the hook lands sooner"
    assert stored[0].labeller == "andy"


@requires_chromium
def test_the_page_advances_to_the_next_unlabelled_pair(
    page: Page, console: str, seeded: RunRecord
) -> None:
    _open(page, console)
    expect(page.locator("#progress-count")).to_have_text("You voted on 0 of 2 pairs.")

    first = page.locator("#pair-asset").inner_text()
    page.click("#choose-first")

    expect(page.locator("#progress-count")).to_have_text("You voted on 1 of 2 pairs.")
    assert page.locator("#pair-asset").inner_text() != first

    page.click("#choose-tie")
    expect(page.locator("#progress-count")).to_have_text("You voted on 2 of 2 pairs.")
    expect(page.locator("#empty")).to_contain_text("To change a vote, select a pair")


@requires_chromium
def test_an_answered_pair_can_be_reopened_and_re_labelled(
    page: Page, console: str, seeded: RunRecord
) -> None:
    _open(page, console)
    _show(page, "social")
    page.click("#choose-first")
    expect(page.locator("#pair-asset")).to_have_text("Email")

    _show(page, "social")
    page.fill("#reason", "on reflection")
    page.click("#choose-second")
    # Wait for the page to advance, i.e. for the POST to land, before reading the file.
    expect(page.locator("#pair-asset")).to_have_text("Email")

    # Append-only: both answers are on disk, and the last one is the one that counts.
    assert len(labels.load_all()) == 2
    latest = labels.latest_by_comparison()
    assert len(latest) == 1
    assert next(iter(latest.values())).reason == "on reflection"


@requires_chromium
def test_a_tie_is_offered_and_recorded(page: Page, console: str, seeded: RunRecord) -> None:
    # Ties are excluded from the agreement rate, not split — but a human forced to pick when they
    # genuinely cannot tell injects noise into the very number the report exists to produce.
    _open(page, console)
    page.click("#choose-tie")
    assert labels.load_all()[0].winner == "tie"


@requires_chromium
def test_generated_email_html_renders_only_in_a_script_free_sandboxed_iframe(
    page: Page, console: str, seeded: RunRecord
) -> None:
    _open(page, console)
    _show(page, "email")

    frames = page.locator("#candidates iframe.rendered-html")
    expect(frames).to_have_count(2)
    for index in range(2):
        sandbox = frames.nth(index).get_attribute("sandbox")
        assert sandbox is not None, "generated HTML must be sandboxed"
        assert "allow-scripts" not in sandbox
        assert frames.nth(index).get_attribute("srcdoc")

    # The markup never entered this document — it would have brought an <h1> with it.
    expect(page.locator("#candidates h1")).to_have_count(0)


@requires_chromium
def test_a_run_with_nothing_to_compare_says_so(page: Page, console: str, label_file: Path) -> None:
    runs.save(_record("r-0001", {"error": "validation_error", "details": []}))
    page.goto(f"{console}/compare?run_id=r-0001")

    expect(page.locator("#empty")).to_contain_text("no pairs to compare")
    expect(page.locator("#verdict-form")).to_be_hidden()


@requires_chromium
def test_opening_the_page_with_no_run_explains_how_to(
    page: Page, console: str, label_file: Path
) -> None:
    page.goto(f"{console}/compare")
    expect(page.locator("#empty")).to_contain_text("No result is selected")
    expect(page.locator("#empty")).to_contain_text("Make a promo kit")


@requires_chromium
def test_the_inspect_page_links_to_the_run_s_comparison(
    page: Page, console: str, label_file: Path
) -> None:
    # The one change to a Phase 2a file: an anchor from the run header into this page.
    runs.save(_record("r-0001", _kit()))
    page.goto(f"{console}/")
    page.click("#history-list .history-button[data-run-id='r-0001']")

    expect(page.locator("#compare-link")).to_have_attribute("href", "/compare?run_id=r-0001")


# --- the Harbour design: the shell and the words (issue 38) -------------------------------------


@requires_chromium
def test_the_compare_page_has_the_shell_and_words_for_people(
    page: Page, console: str, seeded: RunRecord
) -> None:
    _open(page, console)

    expect(page.locator("header.nav .brand-name")).to_have_text("Promo-kit")
    expect(page.locator("header.nav nav a[aria-current='page']")).to_have_text("Compare and vote")
    expect(page.locator("h1")).to_have_text("Compare and vote")
    expect(page.locator("#labeller")).to_have_text("andy")
    expect(page.locator("label[for='reason']")).to_have_text("Why? (optional)")
    assert page.locator(".verdict-buttons button").all_inner_texts() == [
        "Left is better",
        "Right is better",
        "I cannot tell",
    ]


@requires_chromium
def test_each_pair_says_in_words_if_it_has_a_vote(
    page: Page, console: str, seeded: RunRecord
) -> None:
    # The status of a pair is words and a colour, never a mark only.
    _open(page, console)
    rows = page.locator("#pair-list .history-button")
    assert [row.locator(".pill").inner_text() for row in rows.all()] == ["No vote", "No vote"]

    _show(page, "social")
    page.click("#choose-tie")

    expect(page.locator("#pair-list .history-button:has-text('Social posts') .pill")).to_have_text(
        "Voted"
    )
    expect(page.locator("#pair-list .history-button:has-text('Email') .pill")).to_have_text(
        "No vote"
    )
    expect(page.locator("#pair-list .history-button[aria-current='true']")).to_contain_text("Email")


@requires_chromium
def test_the_run_and_the_export_of_the_votes_are_in_technical_details(
    page: Page, console: str, seeded: RunRecord
) -> None:
    _open(page, console)

    details = page.locator("#technical")
    assert details.get_attribute("open") is None
    expect(page.locator("#run-id")).to_be_hidden()

    details.locator("summary").click()

    expect(page.locator("#run-id")).to_have_text("r-0001")
    expect(details.locator("a")).to_have_attribute("href", "/api/labels/export")


@requires_chromium
@pytest.mark.parametrize("width", [320, 1280])
def test_the_compare_page_does_not_scroll_sideways(
    page: Page, console: str, seeded: RunRecord, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    _open(page, console)

    assert not page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    ), f"the compare page is wider than a {width} px screen"
