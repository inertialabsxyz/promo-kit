"""Phase 1 integration tests: the response contract, auth, and validation of the live app.

Every generator is still a stub that raises, so each asset slot comes back ``status:"error"`` —
which is exactly what proves the fan-out, fail-soft wrapping, and response shape are wired
(architecture §5). Content is irrelevant here, so the stub provider is injected via conftest.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

VALID_EVENT = {"event": {"title": "Jazz Night", "description": "Live jazz all evening."}}


def test_promokit_returns_exactly_the_four_asset_slots(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.post("/promokit", json=VALID_EVENT, headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["assets"]) == {"social", "poster", "landing", "email"}
    assert isinstance(body["generatedAt"], str)


def test_promokit_slots_report_error_while_generators_are_stubs(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assets = client.post("/promokit", json=VALID_EVENT, headers=auth_headers).json()["assets"]
    # Landing (Phase 2c) is implemented — its deterministic base path always returns ``ok``.
    assert assets["landing"]["status"] == "ok"
    # The remaining generators are still stubs, so their slots stay ``error`` (fail-soft proof).
    for slot in ("social", "poster", "email"):
        assert assets[slot]["status"] == "error"
        assert assets[slot]["message"]


def test_missing_api_key_is_401(client: TestClient) -> None:
    resp = client.post("/promokit", json=VALID_EVENT)
    assert resp.status_code == 401


def test_bad_api_key_is_401(client: TestClient) -> None:
    resp = client.post("/promokit", json=VALID_EVENT, headers={"Authorization": "Bearer wrong"})
    assert resp.status_code == 401


def test_invalid_body_is_structured_400(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post(
        "/promokit", json={"event": {"title": "No description"}}, headers=auth_headers
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["error"] == "validation_error"
    assert body["details"]


def test_regenerate_dispatches_to_single_asset(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.post(
        "/promokit/regenerate",
        json={
            "asset": "social",
            "event": {"title": "Jazz Night", "description": "Live jazz."},
            "options": {"tweakHint": "more playful"},
        },
        headers=auth_headers,
    )
    assert resp.status_code == 200
    # Dispatch works; the generator is still a stub, so this asset is an error object.
    assert resp.json()["status"] == "error"


def test_health_is_open(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
