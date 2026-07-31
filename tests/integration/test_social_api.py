"""Integration tests for the social slot end-to-end (FR-2, FR-7).

These exercise the live app against replayed cassettes, so they need recorded content. Two of the
three tests drive the full ``/promokit`` fan-out, so social cassettes alone are not enough — the
guard is ``cassettes_recorded()``, which requires every LLM-backed asset. Until those exist
(recorded once with ``PROMOKIT_RECORD=1`` + a real key), the whole module skips cleanly so
``make check`` stays green offline. In record mode it runs to write them.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import CASSETTE_ROOT, KitCassetteProvider, cassettes_recorded
from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.providers.cassette import record_enabled
from promokit.providers.llm import AnthropicProvider, LLMProvider

pytestmark = pytest.mark.skipif(
    not cassettes_recorded() and not record_enabled(),
    reason=(
        "cassettes for every LLM-backed asset are not recorded yet — replay unavailable offline. "
        "Two of these tests drive the whole /promokit fan-out, so social cassettes alone cannot "
        "serve them. Record once with PROMOKIT_RECORD=1 and a real key "
        "(see tests/eval/test_ev2_social.py)."
    ),
)

TEST_API_KEY = "test-key"
GOLDEN_EVENT = {
    "title": "Jazz Night at the Old Mill",
    "description": "An intimate evening of live jazz featuring the Riverside Quartet, "
    "with a bar and small plates available all night.",
    "imageUrl": "https://example.org/img/jazz-night.jpg",
    "category": "Music",
    "eventDate": "2026-08-01T19:00:00+01:00",
    "venue": "The Old Mill, Riverside Hall",
    "price": "£15",
}


def _kit_cassette_provider() -> LLMProvider:
    # Two of these tests drive the whole fan-out, so the provider must span every asset subdir —
    # and on a recording pass must write each generator's cassette into its own (issue #6).
    settings = Settings()
    real = AnthropicProvider(settings) if record_enabled() else None
    return KitCassetteProvider(
        root=CASSETTE_ROOT,
        model=settings.model,
        temperature=settings.temperature,
        real_provider=real,
        record_fallback_asset="social",
    )


@pytest.fixture
def app() -> FastAPI:
    application = create_app()
    application.dependency_overrides[get_settings] = lambda: Settings(api_key=TEST_API_KEY)
    application.dependency_overrides[get_provider] = _kit_cassette_provider
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # Entered so the app's lifespan runs: it starts the shared render browser and, more to the
    # point, stops it once when the client goes away.
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_API_KEY}"}


def test_promokit_social_slot_has_cadence_per_platform(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.post(
        "/promokit",
        json={"event": GOLDEN_EVENT, "options": {"platforms": ["instagram", "x"]}},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    social = resp.json()["assets"]["social"]
    assert social["status"] == "ok"
    got = {(v["platform"], v["variant"]) for v in social["variants"]}
    expected = {
        (platform, cadence)
        for platform in ("instagram", "x")
        for cadence in ("announce", "mid", "lastcall")
    }
    assert got == expected


def test_promokit_social_respects_platform_limits(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.post(
        "/promokit",
        json={"event": GOLDEN_EVENT, "options": {"platforms": ["instagram", "x"]}},
        headers=auth_headers,
    )
    for variant in resp.json()["assets"]["social"]["variants"]:
        if variant["platform"] == "x":
            assert len(variant["text"]) <= 280
        else:
            assert len(variant["text"]) <= 2200


def test_regenerate_social_applies_hint(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post(
        "/promokit/regenerate",
        json={
            "asset": "social",
            "event": GOLDEN_EVENT,
            "options": {"tweakHint": "more playful", "platforms": ["x"]},
        },
        headers=auth_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert {v["variant"] for v in body["variants"]} == {"announce", "mid", "lastcall"}
