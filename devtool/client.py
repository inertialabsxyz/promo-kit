"""The console's HTTP client for the promo-kit service.

This is the only place the API key exists. It is read from the environment once, at construction,
and never appears in a return value, a log line or a stored record (NFR-6).

The client is deliberately non-raising: a ``400`` validation envelope and a ``401`` are things the
console exists to *show*, and a response that does not match ``PromoKitResponse`` is contract drift
worth displaying rather than crashing on.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from types import TracebackType
from typing import Any

import httpx
from pydantic import ValidationError

from promokit.schemas import PromoKitResponse

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://127.0.0.1:8000"

# The service's own per-asset budget is `Settings.asset_timeout_seconds` (45.0), and a whole kit
# fans out several of those. Reading well past it means a slow poster render surfaces as a slow
# response rather than as a client timeout that looks like a service bug.
DEFAULT_TIMEOUT_SECONDS = 120.0

# The service adopts this header as its correlation id but does not echo it back, so the console
# generates its own and records it. Hardcoded rather than imported: `promokit.observability` is
# outside the boundary this package is allowed to import from.
REQUEST_ID_HEADER = "X-Request-ID"


def console_base_url() -> str:
    """The promo-kit instance the console drives."""
    return os.environ.get("PROMOKIT_CONSOLE_BASE_URL", DEFAULT_BASE_URL)


@dataclass(frozen=True)
class ConsoleResponse:
    """One call's outcome: the status code, the parsed body, and how long it took."""

    status_code: int
    body: Any
    duration_seconds: float


class ConsoleClient:
    """Async client for ``POST /promokit`` and ``POST /promokit/regenerate``."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.base_url = console_base_url()
        self.timeout_seconds = timeout_seconds
        # Read once, here. Nothing else in the package ever sees it.
        key = os.environ.get("PROMOKIT_API_KEY", "")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            headers={"Authorization": f"Bearer {key}"},
        )

    async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        """``POST /promokit`` — the whole kit. Successful bodies are checked against the schema."""
        response = await self._post("/promokit", payload, correlation_id)
        if 200 <= response.status_code < 300:
            self._check_contract(response.body, correlation_id)
        return response

    async def regenerate(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        """``POST /promokit/regenerate`` — one asset, optionally steered by a ``tweakHint``."""
        return await self._post("/promokit/regenerate", payload, correlation_id)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> ConsoleClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def _post(
        self, path: str, payload: dict[str, Any], correlation_id: str
    ) -> ConsoleResponse:
        started = time.perf_counter()
        response = await self._client.post(
            path, json=payload, headers={REQUEST_ID_HEADER: correlation_id}
        )
        duration = time.perf_counter() - started
        return ConsoleResponse(
            status_code=response.status_code,
            body=_parse_body(response),
            duration_seconds=duration,
        )

    def _check_contract(self, body: Any, correlation_id: str) -> None:
        try:
            PromoKitResponse.model_validate(body)
        except ValidationError as exc:
            logger.warning(
                "response for %s does not match PromoKitResponse: %s", correlation_id, exc
            )


def _parse_body(response: httpx.Response) -> Any:
    """The JSON body, or a readable stand-in when the service did not send JSON."""
    try:
        return response.json()
    except ValueError:
        return {"error": "non_json_response", "text": response.text}
