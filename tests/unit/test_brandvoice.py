"""Unit tests for brand-voice resolution (FR-8) — passthrough, graceful degradation, SSRF policy.

Every test is offline. Hosts are written as IP literals so the address policy can resolve them
without DNS, and the HTTP layer is a ``httpx.MockTransport`` substituted for the module's client
factory — nothing here opens a socket.
"""

from __future__ import annotations

import asyncio
import inspect
import socket
from collections.abc import Callable

import httpx
import pytest

from promokit import brandvoice
from promokit.config import Settings

# A publicly routable literal — resolvable without DNS, and accepted by the address policy.
PUBLIC_URL = "http://93.184.216.34/post"
Handler = Callable[[httpx.Request], httpx.Response]


def _install_transport(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> list[str]:
    """Route the module's client through ``handler``; returns the list of URLs it was asked for."""
    requested: list[str] = []

    def recording_handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return handler(request)

    def make_client(settings: Settings) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(recording_handler),
            timeout=settings.brand_voice_fetch_timeout_seconds,
            follow_redirects=False,
        )

    monkeypatch.setattr(brandvoice, "_make_client", make_client)
    return requested


def _html(body: str) -> Handler:
    return lambda request: httpx.Response(200, text=body)


def test_resolve_brand_voice_is_a_coroutine_function() -> None:
    # The synchronous httpx.get ran on the event loop inside the per-asset timeout, so one slow
    # link stalled all four generators rather than just its own (checklist blocker 2/4).
    assert inspect.iscoroutinefunction(brandvoice.resolve_brand_voice)


@pytest.mark.asyncio
async def test_pasted_text_passes_through_unchanged() -> None:
    examples = ["We throw the best parties in town!", "Come as you are."]
    assert await brandvoice.resolve_brand_voice(examples) == examples


@pytest.mark.asyncio
async def test_no_links_means_no_client_is_ever_built(monkeypatch: pytest.MonkeyPatch) -> None:
    # The base path must work with no network at all (FR-8).
    def explode(settings: Settings) -> httpx.AsyncClient:
        raise AssertionError("the pasted-text path must not construct an HTTP client")

    monkeypatch.setattr(brandvoice, "_make_client", explode)
    assert await brandvoice.resolve_brand_voice(["pasted post"]) == ["pasted post"]


@pytest.mark.asyncio
async def test_url_is_fetched_and_reduced_to_text(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(
        monkeypatch, _html("<html><body><h1>Hello</h1><p>World  of   voice</p></body></html>")
    )
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == ["Hello World of voice"]


@pytest.mark.asyncio
async def test_unreachable_url_is_skipped_not_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    _install_transport(monkeypatch, boom)
    result = await brandvoice.resolve_brand_voice(["pasted post", PUBLIC_URL])
    assert result == ["pasted post"]  # the failed URL is dropped, base path survives


@pytest.mark.asyncio
async def test_error_status_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, lambda request: httpx.Response(500, text="nope"))
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == []


@pytest.mark.asyncio
async def test_empty_fetch_result_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, _html("  "))
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == []


# --- Address policy (SSRF, architecture §10) -------------------------------------------------

PRIVATE_URLS = [
    "http://127.0.0.1/secrets",  # loopback
    "http://10.0.0.5/internal",  # private
    "http://192.168.1.1/router",  # private
    "http://169.254.169.254/latest/meta-data/",  # link-local: cloud metadata
    "http://[::1]/secrets",  # IPv6 loopback
]


@pytest.mark.asyncio
@pytest.mark.parametrize("url", PRIVATE_URLS)
async def test_private_hosts_are_refused_without_a_request(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    requested = _install_transport(monkeypatch, _html("<p>internal</p>"))
    assert await brandvoice.resolve_brand_voice([url]) == []
    assert requested == []  # refused by policy, so the request is never issued


@pytest.mark.asyncio
async def test_private_hosts_can_be_allowed_on_a_trusted_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(monkeypatch, _html("<p>internal</p>"))
    monkeypatch.setattr(
        brandvoice, "get_settings", lambda: Settings(brand_voice_allow_private_hosts=True)
    )
    assert await brandvoice.resolve_brand_voice(["http://10.0.0.5/internal"]) == ["internal"]


@pytest.mark.asyncio
async def test_unresolvable_host_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    # The DNS failure is simulated, not performed: no test may touch the network, and a resolver
    # that wildcards NXDOMAIN would otherwise hand this host a real, routable address and make the
    # assertion fail. Every other test here uses IP literals, which getaddrinfo answers offline.
    _install_transport(monkeypatch, _html("<p>hi</p>"))

    async def unresolvable(*args: object, **kwargs: object) -> list[object]:
        raise socket.gaierror("name or service not known")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", unresolvable)
    assert await brandvoice.resolve_brand_voice(["http://no-such-host.invalid/post"]) == []


# --- Redirects --------------------------------------------------------------------------------


def _redirecting(target: str) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == PUBLIC_URL:
            return httpx.Response(302, headers={"location": target})
        return httpx.Response(200, text="<p>redirected body</p>")

    return handler


@pytest.mark.asyncio
async def test_redirect_to_a_public_host_is_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = _install_transport(monkeypatch, _redirecting("http://93.184.216.35/elsewhere"))
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == ["redirected body"]
    assert requested == [PUBLIC_URL, "http://93.184.216.35/elsewhere"]


@pytest.mark.asyncio
async def test_redirect_to_a_private_host_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # The whole point of following redirects by hand: a public URL that bounces to the cloud
    # metadata endpoint must be caught on the second hop, which httpx's own following would not do.
    requested = _install_transport(
        monkeypatch, _redirecting("http://169.254.169.254/latest/meta-data/")
    )
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == []
    assert requested == [PUBLIC_URL]  # the metadata endpoint is never contacted


@pytest.mark.asyncio
async def test_redirect_to_a_non_http_scheme_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = _install_transport(monkeypatch, _redirecting("file:///etc/passwd"))
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == []
    assert requested == [PUBLIC_URL]


@pytest.mark.asyncio
async def test_unparseable_caller_url_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: `urlparse` accepts characters httpx refuses, so a caller-supplied example could
    # raise `httpx.InvalidURL` — which is not an `httpx.HTTPError` — straight out of
    # resolve_brand_voice, sinking the whole social/email asset instead of dropping the one link
    # (FR-8: a rejected URL is skipped, not fatal).
    _install_transport(monkeypatch, _html("<p>hi</p>"))
    resolved = await brandvoice.resolve_brand_voice(["pasted post", "http://93.184.216.34/\x00x"])
    assert resolved == ["pasted post"]


@pytest.mark.asyncio
async def test_redirect_loop_terminates(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = _install_transport(
        monkeypatch, lambda request: httpx.Response(302, headers={"location": PUBLIC_URL})
    )
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == []
    assert len(requested) <= brandvoice._MAX_REDIRECTS + 1


# --- Size caps --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_oversized_body_is_skipped_not_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    _install_transport(monkeypatch, _html("x" * (settings.brand_voice_max_bytes + 1)))
    assert await brandvoice.resolve_brand_voice([PUBLIC_URL]) == []


@pytest.mark.asyncio
async def test_extracted_text_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    body_chars = settings.max_brand_voice_chars + 500
    assert body_chars < settings.brand_voice_max_bytes  # within the byte cap, over the text cap
    _install_transport(monkeypatch, _html("y" * body_chars))
    resolved = await brandvoice.resolve_brand_voice([PUBLIC_URL])
    assert len(resolved[0]) == settings.max_brand_voice_chars
