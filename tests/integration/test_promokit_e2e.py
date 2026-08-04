"""End-to-end integration of the assembled system (FR-1, FR-7, FR-9; architecture §4, §11).

Phase 3 validates the whole pipeline now that all four generators are real, covering three things
no single-asset phase could:

* **A fully-populated kit** — one ``POST /promokit`` drives the real fan-out and every slot comes
  back ``status:"ok"`` (FR-1, architecture §4).
* **Fail-soft at the whole-system level** — with one *real* generator swapped for a failing double
  the other three still return live output; only the failed slot reports ``status:"error"``
  (FR-9, §11). EV-7 proves this against four doubles; here three of the four are the real thing.
* **Regenerate against every real generator** — ``POST /promokit/regenerate`` is exercised for
  ``social``, ``email``, ``landing`` and ``poster`` with a steering hint, asserting on fields only
  that asset's real generator can produce, and that the hint reaches the prompt (FR-7). This is the
  regenerate soft-contract deferred from Phase 1.

**Provider.** These tests assert routing, assembly and contract shape, not copy quality, so the
LLM-backed generators run against a scripted double that returns a well-formed reply — the real
prompt building, JSON parsing, limit enforcement and templating all still execute. Copy *content*
is evaluated where it belongs: EV-1/EV-2/EV-4/EV-8 replay recorded cassettes under
``make test-eval``. The cassette-backed whole-kit run is included below and skips cleanly until
those cassettes are recorded, so ``make check`` stays green and offline (the same convention as
``tests/integration/test_social_api.py``).
"""

from __future__ import annotations

import base64
import json
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import TEST_API_KEY, KitCassetteProvider, cassettes_recorded
from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.generators.poster import POSTER_HEIGHT, POSTER_WIDTH
from promokit.providers.llm import Completion, JSONSchema
from promokit.schemas import EventIn, Options

CHROMIUM_SKIP = "Chromium not installed — run `uv run playwright install chromium` (make install)"


def _chromium_ready() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            pw.chromium.launch().close()
        return True
    except Exception:
        return False


# The poster slot renders through Playwright, so the whole-kit module needs a browser.
pytestmark = pytest.mark.skipif(not _chromium_ready(), reason=CHROMIUM_SKIP)

ASSET_NAMES = ["social", "poster", "landing", "email"]
AUTH = {"Authorization": f"Bearer {TEST_API_KEY}"}

# The fully-populated golden record, not a local copy of it: the cassette key is a hash of the
# whole prompt, so the replay test below only resolves if the request is byte-identical to the one
# EV-2/EV-4 recorded.
GOLDEN_PATH = Path(__file__).parents[1] / "eval" / "golden" / "events.json"
EVENT: dict[str, Any] = next(
    record["event"]
    for record in json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    if record["id"] == "jazz-night-full"
)

# One reply satisfying both LLM-backed parsers: social reads the three cadence keys, email reads
# subject/bodyHtml. Keeping it single-shot avoids sniffing prompts to decide who is calling.
_SCRIPTED_REPLY = json.dumps(
    {
        "announce": "Jazz Night at the Old Mill — 1 August, £15. #jazz",
        "mid": "Tickets going fast for Jazz Night at the Old Mill. £15.",
        "lastcall": "Last call: Jazz Night at the Old Mill tonight, £15.",
        "subject": "Jazz Night at the Old Mill",
        "bodyHtml": "<p>Join us for an intimate evening of live jazz.</p>",
    }
)


class _ScriptedProvider:
    """Deterministic LLM double: fixed well-formed reply, recording every prompt it received."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        self.calls.append((system, user))
        return Completion(text=_SCRIPTED_REPLY, input_tokens=0, output_tokens=0)


class _FailingGenerator:
    """Stands in for one real generator and always raises, so its slot must fail soft (FR-9)."""

    def __init__(self, name: str) -> None:
        self.asset = name

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> Any:  # pragma: no cover - the raise is the whole behaviour
        raise RuntimeError(f"forced failure in {self.asset}")


def _build_client(provider: Any) -> TestClient:
    app: FastAPI = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(api_key=TEST_API_KEY)
    app.dependency_overrides[get_provider] = lambda: provider
    return TestClient(app)


@pytest.fixture
def scripted() -> _ScriptedProvider:
    return _ScriptedProvider()


@pytest.fixture
def client(scripted: _ScriptedProvider) -> Iterator[TestClient]:
    # Entered so the app's lifespan runs: the poster slot renders on the shared browser, which the
    # lifespan starts once per client and — the part the suite depends on — stops once.
    with _build_client(scripted) as test_client:
        yield test_client


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


# --- A fully-populated kit (FR-1) ------------------------------------------------------------


def test_promokit_returns_a_fully_populated_four_asset_kit(client: TestClient) -> None:
    response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)
    assert response.status_code == 200
    assets = response.json()["assets"]

    assert set(assets) == set(ASSET_NAMES)
    for name in ASSET_NAMES:
        assert assets[name]["status"] == "ok", f"{name}: {assets[name].get('message')!r}"

    # Each slot carries the fields only its real generator produces (architecture §5).
    assert {v["variant"] for v in assets["social"]["variants"]} == {"announce", "mid", "lastcall"}
    assert assets["poster"]["imageUrl"].startswith("data:image/png;base64,")
    assert assets["poster"]["templateId"] == "default"
    assert assets["landing"]["jsonLd"]["@type"] == "Event"
    assert "{{unsubscribe}}" in assets["email"]["bodyHtml"]


# --- Fail-soft with the other three generators live (FR-9, §11) -------------------------------


@pytest.mark.parametrize("failing", ASSET_NAMES)
def test_one_failing_generator_leaves_the_other_three_live(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    from promokit.generators.base import REGISTRY

    registry = dict(REGISTRY) | {failing: _FailingGenerator(failing)}
    monkeypatch.setattr("promokit.orchestrator.REGISTRY", registry)

    response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)
    assert response.status_code == 200, "a failing generator must never fail the request"
    assets = response.json()["assets"]

    assert assets[failing]["status"] == "error"
    assert assets[failing]["message"], "a failed asset must explain itself"
    for name in ASSET_NAMES:
        if name != failing:
            assert assets[name]["status"] == "ok", f"{name} sank when {failing} failed"


# --- Regenerate against each real generator (FR-7) --------------------------------------------


def _regenerate(client: TestClient, asset: str, hint: str) -> dict[str, Any]:
    response = client.post(
        "/promokit/regenerate",
        json={"asset": asset, "event": EVENT, "options": {"tweakHint": hint}},
        headers=AUTH,
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["status"] == "ok", f"{asset}: {body.get('message')!r}"
    return body


def test_regenerate_social_reaches_the_real_generator(client: TestClient) -> None:
    body = _regenerate(client, "social", "more playful")
    got = {(v["platform"], v["variant"]) for v in body["variants"]}
    assert got == {
        (platform, cadence)
        for platform in ("instagram", "x")
        for cadence in ("announce", "mid", "lastcall")
    }
    # The real generator's EV-2 enforcement ran, not a passthrough.
    for variant in body["variants"]:
        limit = 280 if variant["platform"] == "x" else 2200
        assert len(variant["text"]) <= limit


def test_regenerate_email_reaches_the_real_generator(client: TestClient) -> None:
    body = _regenerate(client, "email", "warmer opening line")
    assert body["subject"]
    # Only the real email template wraps the model's body and keeps the placeholder (NFR-7).
    assert "{{unsubscribe}}" in body["bodyHtml"]
    assert EVENT["title"] in body["bodyHtml"]


def test_regenerate_landing_reaches_the_real_generator(client: TestClient) -> None:
    body = _regenerate(client, "landing", "lean on the riverside setting")
    assert body["metaTitle"] and body["metaDescription"] and body["bodyHtml"]
    assert body["jsonLd"]["@type"] == "Event"
    assert body["jsonLd"]["name"] == EVENT["title"]


def test_regenerate_poster_reaches_the_real_generator(client: TestClient) -> None:
    body = _regenerate(client, "poster", "darker, moodier")
    assert body["templateId"] == "default"
    png = base64.b64decode(body["imageUrl"].split(",", 1)[1])
    assert _png_size(png) == (POSTER_WIDTH, POSTER_HEIGHT)


@pytest.mark.parametrize("asset", ["social", "email"])
def test_regenerate_hint_reaches_the_generator_prompt(
    client: TestClient, scripted: _ScriptedProvider, asset: str
) -> None:
    hint = "mention the free riverside parking"
    _regenerate(client, asset, hint)
    assert scripted.calls, f"{asset}: the generator never called the provider"
    assert any(hint in user for _, user in scripted.calls), (
        f"{asset}: the steering hint never reached the prompt (FR-7)"
    )


def test_regenerate_rejects_an_unknown_asset(client: TestClient) -> None:
    response = client.post(
        "/promokit/regenerate",
        json={"asset": "billboard", "event": EVENT},
        headers=AUTH,
    )
    assert response.status_code == 400
    assert response.json()["error"] == "validation_error"


# --- The same whole-kit run against recorded cassettes ----------------------------------------


@pytest.mark.skipif(
    not cassettes_recorded(),
    reason=(
        "no cassettes recorded yet — whole-kit replay unavailable offline. Record once with "
        "PROMOKIT_RECORD=1 and a real key (see tests/eval/test_ev2_social.py)."
    ),
)
def test_promokit_over_replayed_cassettes_returns_a_full_kit(
    kit_cassette_provider: KitCassetteProvider,
) -> None:
    """The same end-to-end path driven by real recorded model output rather than the double."""
    with _build_client(kit_cassette_provider) as replay_client:
        response = replay_client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert response.status_code == 200
    assets = response.json()["assets"]
    for name in ASSET_NAMES:
        assert assets[name]["status"] == "ok", f"{name}: {assets[name].get('message')!r}"
