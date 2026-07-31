"""Unit tests for the poster's image-URL policy (checklist blocker 3, architecture §10).

`event.imageUrl` is caller-supplied and fetched by the browser, so it gets the same treatment
`brandvoice` gives a brand-voice link: `http(s)` only, no private/loopback/link-local target, and
the check re-applied to every request the page makes so a vetted URL cannot redirect inward.

Every test is offline: hosts are IP literals, which the address policy resolves without DNS, and
the route guard is exercised against a stub route rather than a browser.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from promokit.config import Settings
from promokit.generators import poster

PUBLIC_IMAGE = "https://93.184.216.34/img/hero.jpg"

REFUSED_IMAGE_URLS = [
    "http://127.0.0.1/hero.jpg",  # loopback
    "http://10.0.0.5/hero.jpg",  # private
    "http://192.168.1.1/hero.jpg",  # private
    "http://169.254.169.254/latest/meta-data/",  # link-local: cloud metadata
    "http://[::1]/hero.jpg",  # IPv6 loopback
    "file:///etc/passwd",  # not an http(s) scheme
    "javascript:alert(1)",
]


class _StubRoute:
    """Stands in for a Playwright ``Route``, recording what the guard did with it."""

    def __init__(self, url: str) -> None:
        self.request = _StubRequest(url)
        self.actions: list[str] = []

    async def continue_(self) -> None:
        self.actions.append("continue")

    async def abort(self) -> None:
        self.actions.append("abort")


class _StubRequest:
    def __init__(self, url: str) -> None:
        self.url = url


@pytest.mark.asyncio
async def test_a_public_http_image_is_allowed() -> None:
    assert await poster._is_allowed_image_url(PUBLIC_IMAGE, Settings())


@pytest.mark.asyncio
@pytest.mark.parametrize("url", REFUSED_IMAGE_URLS)
async def test_private_and_non_http_image_urls_are_refused(url: str) -> None:
    assert not await poster._is_allowed_image_url(url, Settings())


@pytest.mark.asyncio
async def test_private_hosts_can_be_allowed_on_a_trusted_network() -> None:
    settings = Settings(brand_voice_allow_private_hosts=True)
    assert await poster._is_allowed_image_url("http://10.0.0.5/hero.jpg", settings)


@pytest.mark.asyncio
async def test_a_resolver_that_never_answers_does_not_stall_the_render(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The check runs inside the render's own budget, so it is bounded rather than left to the
    # per-asset timeout.
    async def never_answers(url: str, settings: Settings) -> bool:
        await asyncio.sleep(30)
        return True

    monkeypatch.setattr(poster, "_passes_address_policy", never_answers)
    settings = Settings(brand_voice_fetch_timeout_seconds=0.05)

    assert not await poster._is_allowed_image_url(PUBLIC_IMAGE, settings)


@pytest.mark.asyncio
async def test_the_route_guard_lets_an_allowed_request_through() -> None:
    route: Any = _StubRoute(PUBLIC_IMAGE)
    await poster._request_guard(Settings())(route)
    assert route.actions == ["continue"]


@pytest.mark.asyncio
async def test_the_route_guard_aborts_a_redirect_to_an_internal_address() -> None:
    # The hop, not just the original URL: a vetted public image that redirects to the metadata
    # endpoint would otherwise be fetched and painted into a PNG returned to the caller.
    route: Any = _StubRoute("http://169.254.169.254/latest/meta-data/")
    await poster._request_guard(Settings())(route)
    assert route.actions == ["abort"]
