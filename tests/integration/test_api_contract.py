"""Integration tests: the response contract, auth, and validation of the live app.

They run with the ``StubLLMProvider`` injected via conftest. Under that stub the two
provider-independent assets (poster renders HTML→PNG, landing is deterministic assembly) return
``status:"ok"``, while the LLM-backed assets (social, email) receive non-JSON stub text, raise,
and fail-soft to ``status:"error"`` — together exercising the fan-out, fail-soft wrapping, and
response-contract shape (architecture §5).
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


def test_promokit_slots_report_status_under_stub_provider(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assets = client.post("/promokit", json=VALID_EVENT, headers=auth_headers).json()["assets"]
    # Provider-independent assets render fully under the stub → ok.
    for slot in ("poster", "landing"):
        assert assets[slot]["status"] == "ok"
    # LLM-backed assets get non-JSON stub text, raise, and fail-soft → error (fail-soft proof).
    for slot in ("social", "email"):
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
    # Dispatch works; under the stub provider the social LLM reply isn't valid JSON, so it
    # fails soft to an error object.
    assert resp.json()["status"] == "error"


def test_health_is_open(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
