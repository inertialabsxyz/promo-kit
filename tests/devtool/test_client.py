"""The HTTP client, driven against a stubbed transport — no service required."""

from __future__ import annotations

import logging
from typing import Any

import httpx
import pytest
from devtool.client import DEFAULT_TIMEOUT_SECONDS, REQUEST_ID_HEADER, ConsoleClient

API_KEY = "super-secret-key"

VALID_KIT: dict[str, Any] = {
    "generatedAt": "2026-08-05T10:00:00Z",
    "assets": {
        "social": {"status": "ok", "variants": [], "message": None},
        "poster": {"status": "ok", "imageUrl": "data:image/png;base64,AAA", "templateId": "t"},
        "landing": {"status": "ok", "metaTitle": "T", "metaDescription": "D", "bodyHtml": "<p/>"},
        "email": {"status": "ok", "subject": "S", "bodyHtml": "<p/>"},
    },
}


@pytest.fixture(autouse=True)
def console_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROMOKIT_CONSOLE_BASE_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("PROMOKIT_API_KEY", API_KEY)


def recording_transport(
    seen: list[httpx.Request], status_code: int = 200, body: Any = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json=VALID_KIT if body is None else body)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_promokit_sends_auth_and_correlation_headers() -> None:
    seen: list[httpx.Request] = []
    async with ConsoleClient(transport=recording_transport(seen)) as client:
        result = await client.promokit({"event": {"title": "T", "description": "D"}}, "console-r-1")

    assert result.status_code == 200
    assert result.body == VALID_KIT
    assert result.duration_seconds >= 0
    assert seen[0].headers["Authorization"] == f"Bearer {API_KEY}"
    assert seen[0].headers[REQUEST_ID_HEADER] == "console-r-1"
    assert str(seen[0].url) == "http://127.0.0.1:8000/promokit"


@pytest.mark.asyncio
async def test_regenerate_posts_the_asset_payload() -> None:
    seen: list[httpx.Request] = []
    payload = {
        "asset": "social",
        "event": {"title": "T", "description": "D"},
        "options": {"tweakHint": "warmer"},
    }
    async with ConsoleClient(transport=recording_transport(seen, body={"status": "ok"})) as client:
        result = await client.regenerate(payload, "console-r-2")

    assert result.status_code == 200
    assert str(seen[0].url) == "http://127.0.0.1:8000/promokit/regenerate"
    assert seen[0].headers[REQUEST_ID_HEADER] == "console-r-2"


@pytest.mark.asyncio
async def test_validation_error_body_is_returned_not_raised() -> None:
    envelope = {"error": "validation_error", "details": [{"loc": ["body", "event", "title"]}]}
    seen: list[httpx.Request] = []
    async with ConsoleClient(transport=recording_transport(seen, 400, envelope)) as client:
        result = await client.promokit({"event": {}}, "console-r-3")

    assert result.status_code == 400
    assert result.body == envelope


@pytest.mark.asyncio
async def test_unauthorised_response_is_returned_not_raised() -> None:
    seen: list[httpx.Request] = []
    body = {"detail": "Invalid or missing API key"}
    async with ConsoleClient(transport=recording_transport(seen, 401, body)) as client:
        result = await client.promokit({"event": {}}, "console-r-4")

    assert result.status_code == 401
    assert result.body == body


@pytest.mark.asyncio
async def test_contract_drift_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    seen: list[httpx.Request] = []
    drifted = {"generatedAt": "2026-08-05T10:00:00Z"}  # no assets
    with caplog.at_level(logging.WARNING):
        async with ConsoleClient(transport=recording_transport(seen, 200, drifted)) as client:
            result = await client.promokit({"event": {}}, "console-r-5")

    assert result.body == drifted
    assert "PromoKitResponse" in caplog.text


@pytest.mark.asyncio
async def test_the_api_key_never_leaves_the_client(caplog: pytest.LogCaptureFixture) -> None:
    # Regression shape: a key that reaches a return value or a log line is a leak (NFR-6).
    seen: list[httpx.Request] = []
    drifted = {"nonsense": True}
    with caplog.at_level(logging.DEBUG):
        async with ConsoleClient(transport=recording_transport(seen, 200, drifted)) as client:
            results = [
                await client.promokit({"event": {}}, "console-r-6"),
                await client.regenerate({"asset": "social", "event": {}}, "console-r-7"),
            ]

    assert API_KEY not in repr(results)
    assert API_KEY not in caplog.text
    assert all(API_KEY not in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_read_timeout_exceeds_the_services_asset_budget() -> None:
    # `Settings.asset_timeout_seconds` is 45.0 and a kit fans out several of those, so a slow
    # render must surface as a slow response, not as a client timeout.
    async with ConsoleClient(transport=recording_transport([])) as client:
        assert DEFAULT_TIMEOUT_SECONDS > 45.0
        assert client.timeout_seconds == DEFAULT_TIMEOUT_SECONDS
