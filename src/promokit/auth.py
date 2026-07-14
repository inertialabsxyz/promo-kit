"""API-key auth (NFR-6, architecture §5, §10).

Every generation endpoint requires a static API key presented as ``Authorization: Bearer <key>``.
Missing or invalid credentials are rejected with ``401``. The comparison is constant-time and the
key is never echoed back.
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from promokit.config import Settings, get_settings


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token.strip()


async def require_api_key(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """FastAPI dependency: reject requests without a valid server API key.

    Fails closed — if no key is configured, all requests are rejected.
    """
    expected = settings.api_key.get_secret_value()
    presented = _extract_bearer(authorization)
    if not expected or not presented or not secrets.compare_digest(presented, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
