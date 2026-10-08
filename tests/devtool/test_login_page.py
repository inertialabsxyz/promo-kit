"""The login page in a real browser — the one path ``TestClient`` cannot vouch for.

The server tests prove the endpoints; they cannot prove that the page's own script posts the right
body, follows the session cookie, and says something useful when the code is wrong.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from playwright.sync_api import Page, expect, sync_playwright

from devtool import server

CODE = "ana-access-code-0001"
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
def page() -> Iterator[Page]:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            yield browser.new_page()
        finally:
            browser.close()


@pytest.fixture
def hosted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("PROMOKIT_CONSOLE_TESTERS", f"ana:{CODE}")
    monkeypatch.setenv("PROMOKIT_CONSOLE_SESSION_SECRET", "s" * 40)
    monkeypatch.setenv("PROMOKIT_CONSOLE_DATABASE_URL", f"sqlite:///{tmp_path / 'console.db'}")
    monkeypatch.setenv("PROMOKIT_CONSOLE_BASE_URL", "http://api.internal")
    monkeypatch.setattr(server, "FAILED_LOGIN_DELAY_SECONDS", 0.0)
    app = server.create_console_app()
    with _serving(app) as base_url:
        yield base_url


@requires_chromium
def test_the_console_sends_a_stranger_to_the_login(page: Page, hosted: str) -> None:
    page.goto(hosted)
    expect(page).to_have_url(f"{hosted}/login")


@requires_chromium
def test_a_wrong_code_says_so_and_stays_on_the_login(page: Page, hosted: str) -> None:
    page.goto(f"{hosted}/login")
    page.fill("#name", "ana")
    page.fill("#code", "not-the-access-code")
    page.click("#login")
    expect(page.locator("#login-error")).to_contain_text(
        "The name or the access code is not correct."
    )
    # Guidelines, "Forms": an error does not clear what the tester typed.
    expect(page.locator("#name")).to_have_value("ana")
    expect(page).to_have_url(f"{hosted}/login")


@requires_chromium
def test_logging_in_opens_the_console_as_that_tester(page: Page, hosted: str) -> None:
    page.goto(f"{hosted}/login")
    page.fill("#name", "ana")
    page.fill("#code", CODE)
    page.click("#login")
    expect(page).to_have_url(f"{hosted}/")
    expect(page.locator("#who")).to_have_text("ana")
    expect(page.locator("#session")).to_be_visible()

    page.click("text=Sign out")
    expect(page).to_have_url(f"{hosted}/login")


@requires_chromium
@pytest.mark.parametrize("width", [320, 1280])
def test_the_login_page_has_the_shell_and_fits_the_screen(
    page: Page, hosted: str, width: int
) -> None:
    # The page of the login has the Harbour shell and words. The login itself is the same: the
    # same two fields, the same `POST /login`, the same cookie (the tests above).
    page.set_viewport_size({"width": width, "height": 700})
    page.goto(f"{hosted}/login")

    expect(page.locator("header.nav .brand-name")).to_have_text("Promo-kit")
    # A person who is not signed in gets no navigation: each area needs a session.
    expect(page.locator("header.nav nav")).to_have_count(0)
    expect(page.locator("h1")).to_have_text("Sign in")
    expect(page.locator("label[for='name']")).to_have_text("Name")
    expect(page.locator("label[for='code']")).to_have_text("Access code")
    expect(page.locator("#login")).to_have_text("Sign in")
    assert not page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    )
    # The font and the tokens load with no session: `/static/` is open.
    page.wait_for_function("document.fonts.status === 'loaded'")
    assert page.evaluate("document.fonts.check('16px Inter')")
    assert page.evaluate("getComputedStyle(document.documentElement).backgroundColor") == (
        "rgb(243, 246, 245)"
    )
