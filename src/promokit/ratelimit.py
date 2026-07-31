"""Per-key request rate limiting (production checklist blocker 8).

Without it a single authenticated caller can drive unbounded LLM spend and unbounded Chromium
launches — the same concurrency question as blocker 3, asked at the edge. The bound comes from
``Settings.rate_limit_per_minute`` and is applied per API key, over a sliding 60-second window.

The counters live **in process**. promo-kit is stateless and single-region by design (D1), so a
shared store (Redis) would reintroduce exactly the state the service exists without — it is listed
under "Explicitly out of scope" in the production checklist. The consequence is that the effective
limit is per instance, which `docs/deployment.md` records.

Wired as a dependency on both POST routes in ``app.py`` (frozen), declared *after*
``require_api_key`` so the caller is already authenticated here. ``GET /health`` carries no
dependency and is therefore never rate limited.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections import deque
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from promokit.auth import _extract_bearer
from promokit.config import Settings, get_settings

WINDOW_SECONDS = 60.0
"""Width of the sliding window. ``rate_limit_per_minute`` names the period, so it is fixed."""


def _now() -> float:
    """Monotonic clock for the window — indirected so tests can advance time without sleeping."""
    return time.monotonic()


def _bucket_key(request: Request) -> str:
    """Bucket id for the authenticated caller.

    The credential is parsed exactly as ``require_api_key`` parsed it, so scheme-casing or
    whitespace variants of one key cannot each be handed a fresh budget. It is hashed because the
    buckets outlive the request and a raw shared secret should not sit in a process-lifetime map
    (NFR-6).
    """
    token = _extract_bearer(request.headers.get("authorization")) or ""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _buckets(request: Request) -> dict[str, deque[float]]:
    """Hit timestamps per caller, scoped to the app instance rather than the module.

    One app per process in production; in tests it means each app fixture starts with an empty
    limiter instead of inheriting another test's counters.
    """
    state = request.app.state
    buckets: dict[str, deque[float]] | None = getattr(state, "rate_limit_buckets", None)
    if buckets is None:
        buckets = {}
        state.rate_limit_buckets = buckets
    return buckets


async def enforce_rate_limit(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Reject a caller over ``rate_limit_per_minute`` with ``429``, otherwise admit the request."""
    # No `await` below: the read-modify-write of this caller's bucket cannot interleave with
    # another request on the event loop, so the counter needs no lock.
    now = _now()
    cutoff = now - WINDOW_SECONDS
    hits = _buckets(request).setdefault(_bucket_key(request), deque())
    while hits and hits[0] <= cutoff:
        hits.popleft()
    if len(hits) >= settings.rate_limit_per_minute:
        # When the window is full, the budget frees up as its oldest hit ages out. A
        # non-positive limit admits nothing, so there is no oldest hit to wait on — the caller is
        # told to come back after a full window.
        expires_at = hits[0] + WINDOW_SECONDS if hits else now + WINDOW_SECONDS
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(max(1, math.ceil(expires_at - now)))},
        )
    hits.append(now)
