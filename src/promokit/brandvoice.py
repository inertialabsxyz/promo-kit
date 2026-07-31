"""Brand-voice resolution (FR-8).

The host supplies brand-voice examples as either pasted post text or links. Pasted text is the
reliable base path and passes through unchanged. A link is opt-in enrichment: it is fetched and
its text extracted. An unreachable, rejected or oversized URL is **skipped, not fatal** — graceful
degradation so the base path always works (FR-8/FR-9). Social and email consume the result as
few-shot voice.

The URL is caller-supplied and therefore untrusted (architecture §10, checklist blocker 4), so the
fetch is bounded on three axes: scheme (``http``/``https`` only), host (private, loopback and
link-local addresses are refused, re-checked on every redirect hop), and size (the body is read
under a byte cap and the extracted text is capped again). It is also fully asynchronous — the
previous synchronous ``httpx.get`` ran on the event loop inside the per-asset timeout, so one slow
link stalled all four generators, not just its own.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlparse

import httpx

from promokit.config import Settings, get_settings

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_ALLOWED_SCHEMES = frozenset({"http", "https"})
# Enough to clear the usual http→https / bare→www hops without becoming a redirect treadmill.
_MAX_REDIRECTS = 3


async def resolve_brand_voice(examples: list[str]) -> list[str]:
    """Turn raw brand-voice examples into plain-text few-shot snippets.

    Non-URL entries pass through verbatim. URL entries are fetched and reduced to text; any that
    are rejected, fail to fetch, exceed the size cap or yield no text are silently dropped.
    """
    settings = get_settings()
    if not any(_is_url(example) for example in examples):
        return list(examples)  # base path: no links, so no client and no network at all

    resolved: list[str] = []
    async with _make_client(settings) as client:
        for example in examples:
            if not _is_url(example):
                resolved.append(example)
                continue
            text = await _fetch_text(client, example.strip(), settings)
            if text:
                resolved.append(text)
    return resolved


def _is_url(example: str) -> bool:
    return bool(_URL_RE.match(example.strip()))


def _make_client(settings: Settings) -> httpx.AsyncClient:
    """The client used for link fetching.

    Redirects are followed manually (``follow_redirects=False``) so every hop's host is re-checked
    against the address policy — httpx's own redirect following would only validate the first URL.
    Tests substitute a mock transport here so no test touches the network.
    """
    return httpx.AsyncClient(
        timeout=settings.brand_voice_fetch_timeout_seconds, follow_redirects=False
    )


async def _fetch_text(client: httpx.AsyncClient, url: str, settings: Settings) -> str | None:
    """Fetch ``url`` and extract readable text, or ``None`` if it is rejected/unreachable/empty."""
    body = await _fetch_body(client, url, settings)
    if body is None:
        return None
    text = _strip_html(body)
    if not text:
        return None
    return text[: settings.max_brand_voice_chars]


async def _fetch_body(client: httpx.AsyncClient, url: str, settings: Settings) -> str | None:
    """Fetch the body under the size cap, re-validating the target at every redirect hop."""
    for _ in range(_MAX_REDIRECTS + 1):
        if not await _is_fetchable(url, settings):
            return None
        try:
            async with client.stream("GET", url) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        return None
                    url = str(response.url.join(location))
                    continue
                response.raise_for_status()
                return await _read_bounded(response, settings.brand_voice_max_bytes)
        except (httpx.HTTPError, httpx.InvalidURL):
            # `InvalidURL` is not an `HTTPError`, and it is reachable from the caller's own URL:
            # `urlparse` accepts characters httpx refuses, so the scheme/host checks pass and the
            # request constructor is what raises. It means the same thing as a connection failure
            # — this link is not fetchable — so FR-8 skips it rather than sinking the asset.
            return None
    return None  # too many hops


async def _read_bounded(response: httpx.Response, max_bytes: int) -> str | None:
    """Read the body, abandoning it as soon as it exceeds ``max_bytes``.

    Oversized bodies are skipped rather than truncated: half a document is not a voice example,
    and the cap exists so a hostile link cannot spend the service's memory or prompt budget.
    """
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body.extend(chunk)
        if len(body) > max_bytes:
            return None
    return body.decode(response.encoding or "utf-8", errors="replace")


async def _is_fetchable(url: str, settings: Settings) -> bool:
    """True when ``url`` passes the scheme and address policy for an untrusted target."""
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        return False
    host = parsed.hostname
    if not host:
        return False
    if settings.brand_voice_allow_private_hosts:
        return True
    return await _resolves_to_public_addresses(host)


async def _resolves_to_public_addresses(host: str) -> bool:
    """Resolve ``host`` and require *every* address it maps to be publicly routable.

    Every address, not just the first: a host that resolves to both a public and an internal
    address would otherwise be reachable on a retry. Resolution runs on the loop's resolver so it
    does not block the event loop the way the previous synchronous fetch did.
    """
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    if not infos:
        return False
    return all(_is_public_address(str(info[4][0])) for info in infos)


def _is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _strip_html(html: str) -> str:
    """Crudely reduce HTML to whitespace-collapsed text (no heavy parser dependency)."""
    without_tags = _TAG_RE.sub(" ", html)
    return _WS_RE.sub(" ", without_tags).strip()
