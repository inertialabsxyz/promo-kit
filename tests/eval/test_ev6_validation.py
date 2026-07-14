"""EV-6 — Input validation (FR-10).

Malformed or incomplete requests must return a structured ``400`` ``{error, details}`` — never a
``500``. Runs offline; generators are stubbed but validation rejects before they are ever reached.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

MALFORMED_BODIES: list[dict[str, object]] = [
    {},  # no event at all
    {"event": {}},  # empty event
    {"event": {"title": "Only a title"}},  # missing description
    {"event": {"description": "Only a description"}},  # missing title
    {"event": {"title": 123, "description": "wrong title type"}},  # title not a string
    {"event": "not-an-object"},  # event wrong type
    {"event": {"title": "ok", "description": "ok"}, "options": {"platforms": "should-be-list"}},
]


@pytest.mark.parametrize("body", MALFORMED_BODIES)
def test_malformed_request_is_structured_400_never_500(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, object]
) -> None:
    resp = client.post("/promokit", json=body, headers=auth_headers)
    assert resp.status_code == 400, f"expected 400 for {body!r}, got {resp.status_code}"
    payload = resp.json()
    assert payload["error"] == "validation_error"
    assert payload["details"], "structured 400 must carry validation details"


def test_regenerate_bad_asset_name_is_400(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post(
        "/promokit/regenerate",
        json={"asset": "banner", "event": {"title": "T", "description": "D"}},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "validation_error"


def test_valid_request_is_not_rejected(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post(
        "/promokit",
        json={"event": {"title": "Jazz Night", "description": "Live jazz."}},
        headers=auth_headers,
    )
    assert resp.status_code == 200
