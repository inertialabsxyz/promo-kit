"""Per-key request rate limiting — **Phase 2d stub**.

No rate limiting exists today, so a single authenticated caller can drive unbounded LLM spend and
unbounded Chromium launches (production checklist blocker 8; the same concurrency question as
blocker 3, asked at the edge). Phase 2d implements this module against
``Settings.rate_limit_per_minute``.

It is wired as a dependency on both POST routes **now** — after `require_api_key`, so the limiter
can key on an authenticated caller — leaving Phase 2d only this file to write. The no-op admits
every request.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from promokit.config import Settings, get_settings


async def enforce_rate_limit(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Reject a caller over ``rate_limit_per_minute``, otherwise admit the request.

    Phase 2d stub — owner implements, raising ``HTTPException(429)`` when the budget is spent.
    Allows every request today.
    """
    return None
