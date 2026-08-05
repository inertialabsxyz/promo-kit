"""The dev server's JSON API, with the HTTP client replaced by a fake.

The client dependency is the seam every later phase tests against, so it is exercised here first.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from devtool.client import ConsoleResponse
from fastapi.testclient import TestClient

from devtool import runs, server
from promokit.config import Settings

KIT_BODY: dict[str, Any] = {
    "generatedAt": "2026-08-05T10:00:00Z",
    "assets": {name: {"status": "ok"} for name in ("social", "poster", "landing", "email")},
}


class FakeClient:
    """Records what the server asked for and answers with a fixed body."""

    def __init__(self, status_code: int = 200, body: Any = None) -> None:
        self.status_code = status_code
        self.body = KIT_BODY if body is None else body
        self.calls: list[tuple[str, dict[str, Any], str]] = []

    async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        return self._record("promokit", payload, correlation_id)

    async def regenerate(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        return self._record("regenerate", payload, correlation_id)

    def _record(self, name: str, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse:
        self.calls.append((name, payload, correlation_id))
        return ConsoleResponse(status_code=self.status_code, body=self.body, duration_seconds=0.5)


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def console(fake_client: FakeClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path)
    monkeypatch.setenv("PROMOKIT_CONSOLE_BASE_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("PROMOKIT_CONSOLE_LABELLER", "andy")
    monkeypatch.setenv("PROMOKIT_API_KEY", "super-secret-key")
    app = server.create_console_app()
    app.dependency_overrides[server.get_client] = lambda: fake_client
    return TestClient(app)


def test_golden_route_returns_every_record(console: TestClient) -> None:
    records = console.get("/api/golden").json()
    assert len(records) == 18
    assert records[0]["id"] == "jazz-night-full"


def test_config_returns_the_platform_limits(console: TestClient) -> None:
    config = console.get("/api/config").json()
    assert config["base_url"] == "http://127.0.0.1:8000"
    assert config["labeller"] == "andy"
    assert config["judged_assets"] == ["social", "email"]
    assert config["platform_limits"] == {
        "instagram": {"chars": 2200, "hashtags": 30},
        "x": {"chars": 280},
    }
    # What the page's progress bar projects against: a duration for every shape of call it can
    # make, and the per-asset budget past which the service has already failed the asset soft.
    assert set(config["typical_seconds"]) == {"kit", "social", "poster", "landing", "email"}


def test_the_published_asset_budget_is_the_service_s_own(console: TestClient) -> None:
    # The console may not import the service (NFR-1), so `ASSET_TIMEOUT_SECONDS` is a hand-copied
    # `Settings.asset_timeout_seconds`. This is what stops the copy drifting: the page tells a
    # developer a run "should have failed soft by now", which is only true while the two agree.
    shipped = Settings.model_fields["asset_timeout_seconds"].default
    assert server.ASSET_TIMEOUT_SECONDS == shipped
    assert console.get("/api/config").json()["asset_timeout_seconds"] == shipped


def test_config_contains_no_secret(console: TestClient) -> None:
    assert "super-secret-key" not in console.get("/api/config").text


def test_run_stores_a_record_and_returns_it(console: TestClient, fake_client: FakeClient) -> None:
    event = {"title": "Jazz Night", "description": "Live jazz"}
    response = console.post(
        "/api/run",
        json={"event": event, "options": {"platforms": ["x"]}, "event_id": "jazz-night-full"},
    )

    record = response.json()
    assert response.status_code == 200
    assert record["run_id"] == "r-0001"
    assert record["correlation_id"] == "console-r-0001"
    assert record["event_id"] == "jazz-night-full"
    assert record["asset"] is None and record["hint"] is None
    assert record["status_code"] == 200
    assert record["response"] == KIT_BODY
    assert record["created_at"]

    name, payload, correlation_id = fake_client.calls[0]
    assert (name, correlation_id) == ("promokit", "console-r-0001")
    assert payload == {"event": event, "options": {"platforms": ["x"]}}

    assert console.get("/api/runs/r-0001").json() == record
    assert [summary["run_id"] for summary in console.get("/api/runs").json()] == ["r-0001"]


def test_regenerate_records_the_asset_and_hint(
    console: TestClient, fake_client: FakeClient
) -> None:
    response = console.post(
        "/api/regenerate",
        json={
            "asset": "social",
            "event": {"title": "Jazz Night", "description": "Live jazz"},
            "options": {"tweakHint": "warmer, fewer hashtags"},
        },
    )

    record = response.json()
    assert record["asset"] == "social"
    assert record["hint"] == "warmer, fewer hashtags"
    assert record["correlation_id"] == "console-r-0001"

    name, payload, _ = fake_client.calls[0]
    assert name == "regenerate"
    assert payload["asset"] == "social"
    assert payload["options"] == {"tweakHint": "warmer, fewer hashtags"}


def test_run_ids_stay_monotonic_across_calls(console: TestClient) -> None:
    event = {"title": "Jazz Night", "description": "Live jazz"}
    first = console.post("/api/run", json={"event": event}).json()
    second = console.post("/api/run", json={"event": event}).json()
    assert [first["run_id"], second["run_id"]] == ["r-0001", "r-0002"]


def test_non_2xx_from_the_service_is_stored_not_swallowed(
    console: TestClient, fake_client: FakeClient
) -> None:
    fake_client.status_code = 400
    fake_client.body = {"error": "validation_error", "details": []}
    record = console.post("/api/run", json={"event": {}}).json()
    assert record["status_code"] == 400
    assert record["response"]["error"] == "validation_error"


def test_unknown_run_is_a_404(console: TestClient) -> None:
    assert console.get("/api/runs/r-9999").status_code == 404


def test_empty_store_lists_no_runs(console: TestClient) -> None:
    assert console.get("/api/runs").json() == []


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/api/compare/pairs"), ("post", "/api/labels"), ("get", "/api/labels")],
)
def test_compare_routes_are_phase_3_stubs(console: TestClient, method: str, path: str) -> None:
    response = getattr(console, method)(path)
    assert response.status_code == 501
    assert response.json() == {"error": "not implemented: Phase 3"}


def test_index_serves_the_console_page(console: TestClient) -> None:
    # Phase 1 asserted a 503 naming Phase 2a here; that page now exists, so the route serves it.
    # The missing-page path stays covered by the compare page below, which Phase 3 still owns.
    response = console.get("/")
    assert response.status_code == 200
    assert "promo-kit dev console" in response.text


def test_compare_page_names_the_phase_that_owns_it(console: TestClient) -> None:
    response = console.get("/compare")
    assert response.status_code == 503
    assert "Phase 3" in response.text
    assert "compare.html" in response.text


def test_index_is_served_once_the_page_exists(
    console: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The route's real job, exercised without putting a page in `devtool/static/` — that
    # directory belongs to Phase 2a.
    monkeypatch.setattr(server, "STATIC_DIR", tmp_path)
    (tmp_path / "index.html").write_text("<h1>console</h1>", encoding="utf-8")

    response = console.get("/")
    assert response.status_code == 200
    assert "<h1>console</h1>" in response.text


def test_main_binds_loopback_on_the_configured_port(monkeypatch: pytest.MonkeyPatch) -> None:
    # The console has no auth of its own, so the bind address is a security property, not a
    # default: it must never widen to 0.0.0.0.
    seen: dict[str, Any] = {}

    def fake_run(app: Any, host: str, port: int) -> None:
        seen.update(host=host, port=port)

    monkeypatch.setattr(server.uvicorn, "run", fake_run)

    monkeypatch.delenv("PROMOKIT_CONSOLE_PORT", raising=False)
    server.main()
    assert seen == {"host": "127.0.0.1", "port": 8100}

    monkeypatch.setenv("PROMOKIT_CONSOLE_PORT", "9123")
    server.main()
    assert seen == {"host": "127.0.0.1", "port": 9123}
