"""The app's wiring for the Step 2 modules — lifespan, middleware, rate-limit dependency.

`app.py` is frozen after this phase: Phases 2b, 2c and 2d each implement only their own module and
none edits the app. That only holds if the seams are genuinely reachable, so these tests assert the
hooks are called rather than merely defined — and that today's no-op versions change nothing about
the service's behaviour.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from promokit import browser, observability
from promokit.app import create_app
from promokit.ratelimit import enforce_rate_limit

VALID_EVENT = {"title": "Jazz Night", "description": "Live jazz."}


def test_lifespan_starts_and_stops_the_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def start(settings: Any) -> None:
        calls.append("start")

    async def stop() -> None:
        calls.append("stop")

    monkeypatch.setattr(browser, "start_browser", start)
    monkeypatch.setattr(browser, "stop_browser", stop)

    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
        assert calls == ["start"]
    assert calls == ["start", "stop"]


def test_lifespan_configures_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    configured: list[Any] = []
    monkeypatch.setattr(observability, "configure_logging", configured.append)

    with TestClient(create_app()):
        pass

    assert len(configured) == 1
    assert configured[0].log_level  # the Settings the logging setup will read (Phase 2c)


def test_middleware_logs_one_event_per_request(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(observability, "log_request", lambda **kw: events.append(kw))

    resp = client.post("/promokit", json={"event": VALID_EVENT}, headers=auth_headers)

    assert resp.status_code == 200
    assert len(events) == 1
    assert events[0]["method"] == "POST"
    assert events[0]["path"] == "/promokit"
    assert events[0]["status_code"] == 200
    assert events[0]["duration_seconds"] >= 0
    assert "correlation_id" in events[0]


def test_middleware_logs_rejected_requests_too(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A silent failure is blocker 5's whole complaint, so the unhappy paths must reach the hook.
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(observability, "log_request", lambda **kw: events.append(kw))

    client.post("/promokit", json={"event": VALID_EVENT})  # 401, no auth header
    client.post("/promokit", json={}, headers={"Authorization": "Bearer test-key"})  # 400

    assert [event["status_code"] for event in events] == [401, 400]


def test_middleware_logs_an_unhandled_error_before_it_propagates(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(observability, "log_request", lambda **kw: events.append(kw))

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("unhandled")

    with pytest.raises(RuntimeError), TestClient(app) as client:
        client.get("/boom")

    assert [event["status_code"] for event in events] == [500]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/promokit", {"event": VALID_EVENT}),
        ("/promokit/regenerate", {"asset": "social", "event": VALID_EVENT}),
    ],
)
def test_rate_limit_dependency_guards_both_post_routes(
    app: FastAPI, auth_headers: dict[str, str], path: str, body: dict[str, Any]
) -> None:
    async def deny() -> None:
        raise HTTPException(status_code=429, detail="rate limited")

    app.dependency_overrides[enforce_rate_limit] = deny
    resp = TestClient(app).post(path, json=body, headers=auth_headers)

    assert resp.status_code == 429


def test_rate_limit_runs_after_auth(app: FastAPI) -> None:
    # Phase 2d keys the limit on the caller, so the key must be checked first — and an
    # unauthenticated caller must not be able to consume another key's budget.
    async def deny() -> None:
        raise HTTPException(status_code=429, detail="rate limited")

    app.dependency_overrides[enforce_rate_limit] = deny
    resp = TestClient(app).post("/promokit", json={"event": VALID_EVENT})

    assert resp.status_code == 401


def test_stubs_are_inert(client: TestClient, auth_headers: dict[str, str]) -> None:
    # The phase boundary rule: every stub is a no-op, not a NotImplementedError, so the service
    # stays deployable and both gates stay green with none of Step 2 implemented.
    resp = client.post("/promokit", json={"event": VALID_EVENT}, headers=auth_headers)
    assert resp.status_code == 200


def test_correlation_id_is_real_now_that_observability_is_implemented() -> None:
    # Supersedes this module's original assertion that `new_correlation_id()` returned "": Phase 2c
    # implements the module, so the id must be a real, unique value the middleware can trace with.
    first, second = observability.new_correlation_id(), observability.new_correlation_id()
    assert first and second and first != second


@pytest.mark.asyncio
async def test_render_slot_admits_the_caller() -> None:
    async with browser.render_slot():
        pass  # the no-op pool must not block the current per-request Playwright launch
