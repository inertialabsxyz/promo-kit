"""Integration tests for per-key rate limiting (production checklist blocker 8).

The limiter is a dependency on both POST routes, so it is exercised through the live app rather
than called directly. The bound is driven from a low ``Settings`` override instead of sending
hundreds of requests, and the window is advanced by monkeypatching ``ratelimit._now`` rather than
sleeping, so the suite stays fast and offline.

Requests target ``POST /promokit/regenerate`` for the ``landing`` asset: deterministic assembly
with no LLM call and no browser launch, so each admitted request costs almost nothing while still
being a real trip through auth and the limiter.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from promokit import ratelimit
from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.providers import StubLLMProvider

LIMIT = 3
KEY_A = "key-a"
KEY_B = "key-b"
REGENERATE_BODY = {
    "asset": "landing",
    "event": {"title": "Jazz Night", "description": "Live jazz all evening."},
}


def headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def use_key(app: FastAPI, key: str) -> None:
    """Point the app's configured server key at ``key``, keeping the same low limit."""
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=key, provider="stub", rate_limit_per_minute=LIMIT
    )


@pytest.fixture
def limited_app() -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_provider] = lambda: StubLLMProvider()
    use_key(app, KEY_A)
    return app


@pytest.fixture
def limited_client(limited_app: FastAPI) -> TestClient:
    return TestClient(limited_app)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[float], None]]:
    """A controllable monotonic clock for the limiter; the yielded callable advances it."""
    current = 1_000.0

    def advance(seconds: float) -> None:
        nonlocal current
        current += seconds

    monkeypatch.setattr(ratelimit, "_now", lambda: current)
    yield advance


def exhaust(client: TestClient, key: str) -> None:
    """Spend exactly the configured budget for ``key``; every request must be admitted."""
    for _ in range(LIMIT):
        resp = client.post("/promokit/regenerate", json=REGENERATE_BODY, headers=headers(key))
        assert resp.status_code == 200


def test_requests_within_the_budget_are_admitted(limited_client: TestClient) -> None:
    exhaust(limited_client, KEY_A)


def test_request_over_the_budget_is_429(limited_client: TestClient) -> None:
    exhaust(limited_client, KEY_A)
    resp = limited_client.post("/promokit/regenerate", json=REGENERATE_BODY, headers=headers(KEY_A))
    assert resp.status_code == 429


def test_429_carries_a_retry_after_header(limited_client: TestClient) -> None:
    exhaust(limited_client, KEY_A)
    resp = limited_client.post("/promokit/regenerate", json=REGENERATE_BODY, headers=headers(KEY_A))
    assert resp.status_code == 429
    retry_after = int(resp.headers["Retry-After"])
    assert 1 <= retry_after <= ratelimit.WINDOW_SECONDS


def test_budget_resets_after_the_window(
    limited_client: TestClient, clock: Callable[[float], None]
) -> None:
    exhaust(limited_client, KEY_A)
    blocked = limited_client.post(
        "/promokit/regenerate", json=REGENERATE_BODY, headers=headers(KEY_A)
    )
    assert blocked.status_code == 429

    clock(ratelimit.WINDOW_SECONDS + 1)

    resp = limited_client.post("/promokit/regenerate", json=REGENERATE_BODY, headers=headers(KEY_A))
    assert resp.status_code == 200


def test_limit_is_per_key_not_global(limited_app: FastAPI, limited_client: TestClient) -> None:
    exhaust(limited_client, KEY_A)
    assert (
        limited_client.post(
            "/promokit/regenerate", json=REGENERATE_BODY, headers=headers(KEY_A)
        ).status_code
        == 429
    )

    # Same app, same limiter state — only the presented credential changes.
    use_key(limited_app, KEY_B)

    resp = limited_client.post("/promokit/regenerate", json=REGENERATE_BODY, headers=headers(KEY_B))
    assert resp.status_code == 200


def test_health_is_never_rate_limited(limited_client: TestClient) -> None:
    exhaust(limited_client, KEY_A)
    assert (
        limited_client.post(
            "/promokit/regenerate", json=REGENERATE_BODY, headers=headers(KEY_A)
        ).status_code
        == 429
    )

    for _ in range(LIMIT * 3):
        resp = limited_client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
