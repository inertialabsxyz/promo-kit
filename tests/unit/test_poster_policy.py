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


class _StubResponse:
    """Stands in for a Playwright ``APIResponse``: a 200 carrying ``body``, or a 302 to
    ``location``."""

    def __init__(self, body: bytes, location: str | None = None) -> None:
        self.status = 302 if location is not None else 200
        self.headers: dict[str, str] = {"content-type": "image/png"}
        if location is not None:
            self.headers["location"] = location
        self._body = body

    async def body(self) -> bytes:
        return self._body


class _StubRoute:
    """Stands in for a Playwright ``Route``, recording what the guard did with it.

    The guard fetches the body itself rather than calling ``continue_``: it walks redirect hops so
    each is re-checked against the address policy, and it needs the bytes to apply
    ``poster_image_max_bytes``. Nothing here touches the network — the fetch is this stub.
    """

    def __init__(
        self,
        url: str,
        body: bytes = b"png-bytes",
        redirects: dict[str, str] | None = None,
    ) -> None:
        self.request = _StubRequest(url)
        self.actions: list[str] = []
        self.fetched: list[str] = []
        self._body = body
        self._redirects = redirects or {}

    async def fetch(self, url: str, max_redirects: int) -> _StubResponse:
        # `max_redirects=0` is what makes the hops the guard's own to walk and re-check, so this
        # stub hands each redirect straight back instead of following it.
        assert max_redirects == 0, "the guard must not delegate redirects to the browser"
        self.fetched.append(url)
        location = self._redirects.get(url)
        if location is not None:
            return _StubResponse(b"", location=location)
        return _StubResponse(self._body)

    async def fulfill(self, response: _StubResponse, body: bytes) -> None:
        self.actions.append("fulfill")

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
    assert route.actions == ["fulfill"]
    assert route.fetched == [PUBLIC_IMAGE]


@pytest.mark.asyncio
async def test_the_route_guard_aborts_a_request_to_an_internal_address() -> None:
    route: Any = _StubRoute("http://169.254.169.254/latest/meta-data/")
    await poster._request_guard(Settings())(route)
    assert route.actions == ["abort"]
    assert route.fetched == [], "an address the policy refuses must not be fetched at all"


@pytest.mark.asyncio
async def test_the_route_guard_re_checks_a_redirect_hop_against_the_address_policy() -> None:
    """The hop, not just the original URL (architecture §10).

    A vetted public image that redirects to the metadata endpoint would otherwise be fetched and
    painted into a PNG handed back to the caller. The browser used to re-invoke this handler for
    each hop; the guard now walks them itself, so the re-check is this module's to prove — hoisting
    it out of the loop is an SSRF regression that nothing else in the suite would catch.
    """
    internal = "http://169.254.169.254/latest/meta-data/"
    route: Any = _StubRoute(PUBLIC_IMAGE, redirects={PUBLIC_IMAGE: internal})

    await poster._request_guard(Settings())(route)

    assert route.actions == ["abort"]
    assert route.fetched == [PUBLIC_IMAGE], "the internal hop must never be fetched"


@pytest.mark.asyncio
async def test_the_route_guard_gives_up_on_an_endless_redirect_chain() -> None:
    # The hop walk is bounded, so a URL redirecting to itself costs the render a fixed number of
    # fetches rather than spinning inside the per-asset budget.
    route: Any = _StubRoute(PUBLIC_IMAGE, redirects={PUBLIC_IMAGE: PUBLIC_IMAGE})

    await poster._request_guard(Settings())(route)

    assert route.actions == ["abort"]
    assert len(route.fetched) == poster._MAX_IMAGE_REDIRECTS + 1


@pytest.mark.asyncio
async def test_the_route_guard_aborts_a_body_over_the_size_cap() -> None:
    # The size half of the untrusted-input rule: `event.imageUrl` is the one caller-supplied fetch
    # that had no byte bound at all until `poster_image_max_bytes` (architecture §10).
    route: Any = _StubRoute(PUBLIC_IMAGE, body=b"x" * 2_000)
    await poster._request_guard(Settings(poster_image_max_bytes=1_000))(route)
    assert route.actions == ["abort"]
