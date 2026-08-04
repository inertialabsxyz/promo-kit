"""The cross-phase contracts no single hardening phase could test (production checklist).

The production hardening run was split across parallel phases with disjoint file ownership, so each
phase could only *mock* what its neighbours owned. Phase 2a proved social's platform calls overlap;
Phase 2b proved one browser is reused; Phase 2c proved the fail-soft path emits a log line; Phase
2d proved the limiter returns ``429`` and shipped the container. Nobody proved they hold *together*
through the real app — which is the only form in which they will actually run.

Four contracts, each of which spans at least two phases:

* **The four-slot smoke test** deferred by Phase 2d — one ``POST /promokit`` returns all four slots
  ``status:"ok"`` over replayed cassettes, social carrying three cadences per platform. This is the
  assertion Phase 2a's concurrency fix and Phase 2d's image jointly exist to make true; the live-key
  version of it over HTTPS is the one check that cannot be automated offline (see
  ``docs/deployment.md``).
* **Fail-soft *and* observability at once** — Phase 1 tested that a failing generator leaves the
  other three alive; Phase 2c tested that a failing generator is logged. Blocker 5's actual failure
  mode needs both: a slot that fails soft and is *also* visible to someone other than the caller.
* **Rate limiting does not break the kit** — the limiter sits in front of the same route the
  orchestrator answers, so an admitted request must still produce a whole kit, with its correlation
  id in the logs.
* **Bounded input end to end** — Phase 1's caps are enforced by Pydantic, but what matters is the
  boundary behaviour through the real app: a structured ``400``, never a ``500`` (EV-6, FR-10).

Everything here runs offline: cassette replay for model content, a scripted double where content is
irrelevant, and a local Chromium for the poster.
"""

from __future__ import annotations

import base64
import json
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from conftest import TEST_API_KEY, KitCassetteProvider, cassettes_recorded
from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.generators.poster import POSTER_HEIGHT, POSTER_WIDTH
from promokit.providers.llm import Completion, JSONSchema
from promokit.schemas import SUPPORTED_PLATFORMS, EventIn, Options

CHROMIUM_SKIP = "Chromium not installed — run `uv run playwright install chromium` (make install)"


def _chromium_ready() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            pw.chromium.launch().close()
        return True
    except Exception:
        return False


# Every contract below drives the whole kit, and the poster slot renders through Playwright.
pytestmark = pytest.mark.skipif(not _chromium_ready(), reason=CHROMIUM_SKIP)

ASSET_NAMES = ("social", "poster", "landing", "email")
CADENCES = ("announce", "mid", "lastcall")
AUTH = {"Authorization": f"Bearer {TEST_API_KEY}"}

# The fully-populated golden record itself, not a copy: a cassette key is a hash of the whole
# prompt, so the replay below only resolves if the request is byte-identical to the recorded one.
GOLDEN_PATH = Path(__file__).parents[1] / "eval" / "golden" / "events.json"
EVENT: dict[str, Any] = next(
    record["event"]
    for record in json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    if record["id"] == "jazz-night-full"
)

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
    """Deterministic LLM double: one well-formed reply that both LLM-backed parsers accept."""

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        return Completion(text=_SCRIPTED_REPLY, input_tokens=40, output_tokens=12)


class _FailingGenerator:
    """Stands in for one real generator and always raises, so its slot must fail soft (FR-9)."""

    def __init__(self, name: str) -> None:
        self.asset = name

    async def generate(self, event: EventIn, options: Options, hint: str | None = None) -> Any:
        raise RuntimeError(f"forced failure in {self.asset}")


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    # The app's lifespan calls configure_logging, so structlog is left configured for the process.
    yield
    structlog.reset_defaults()


def _client(provider: Any, settings: Settings | None = None) -> TestClient:
    """A client for an app wired to ``provider``.

    Callers enter it: that runs the lifespan, which starts the process-wide render browser and
    stops it exactly once. A merely-constructed client spins a fresh event loop per request, so the
    shared browser would be started lazily on one request's loop and never stopped.
    """
    app: FastAPI = create_app()
    app.dependency_overrides[get_settings] = lambda: settings or Settings(api_key=TEST_API_KEY)
    app.dependency_overrides[get_provider] = lambda: provider
    return TestClient(app)


def _events(entries: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [entry for entry in entries if entry.get("event") == name]


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _assert_full_kit(body: dict[str, Any]) -> dict[str, Any]:
    """Every slot ``ok`` and carrying the fields only its real generator produces (FR-1, FR-6)."""
    assets: dict[str, Any] = body["assets"]
    assert set(assets) == set(ASSET_NAMES)
    for name in ASSET_NAMES:
        assert assets[name]["status"] == "ok", f"{name}: {assets[name].get('message')!r}"

    # Social: three cadences for every requested platform (FR-2) — the shape Phase 2a's fan-out
    # has to preserve, and the one that fails on live traffic if it regresses to a serial loop.
    got = {(v["platform"], v["variant"]) for v in assets["social"]["variants"]}
    assert got == {(platform, cadence) for platform in SUPPORTED_PLATFORMS for cadence in CADENCES}

    assert assets["poster"]["imageUrl"].startswith("data:image/png;base64,")
    assert assets["landing"]["jsonLd"]["@type"] == "Event"
    assert "{{unsubscribe}}" in assets["email"]["bodyHtml"]
    return assets


# --- The four-slot smoke test, offline (blocker 1, blocker 2) ---------------------------------


@pytest.mark.skipif(
    not cassettes_recorded(),
    reason=(
        "no cassettes recorded yet — whole-kit replay unavailable offline. Record once with "
        "PROMOKIT_RECORD=1 and a real key (see tests/eval/test_ev2_social.py)."
    ),
)
def test_a_full_kit_returns_four_ok_slots_over_replayed_cassettes(
    kit_cassette_provider: KitCassetteProvider,
) -> None:
    """The offline half of blocker 1's sign-off condition.

    The other half — the same four ``status:"ok"`` slots against a live key over HTTPS — makes
    billed provider calls and is therefore run by hand; ``docs/deployment.md`` carries the command
    and its pass condition. What is asserted here is everything that does *not* require the key:
    the routing, the fan-out, the contract shape, and a poster that really decodes to 1080x1350.
    """
    with _client(kit_cassette_provider) as client:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert response.status_code == 200
    assets = _assert_full_kit(response.json())

    png = base64.b64decode(assets["poster"]["imageUrl"].split(",", 1)[1])
    assert _png_size(png) == (POSTER_WIDTH, POSTER_HEIGHT)


# --- Fail-soft and observability, together (FR-9, EV-7, NFR-4, blocker 5) ----------------------


@pytest.mark.parametrize("failing", ASSET_NAMES)
def test_a_failed_slot_is_both_survivable_and_visible(
    monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """Both halves of blocker 5 in one request, which is the only place they can disagree.

    Fail-soft without a log line is the invisible-failure bug: the host sees ``status:"error"`` and
    nobody else ever knows. A log line without fail-soft is a sunk request. Phase 1 and Phase 2c
    each proved one half against their own app; this proves the same request satisfies both.
    """
    from promokit.generators.base import REGISTRY

    monkeypatch.setattr(
        "promokit.orchestrator.REGISTRY", dict(REGISTRY) | {failing: _FailingGenerator(failing)}
    )

    with _client(_ScriptedProvider()) as client, capture_logs() as entries:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    # Fail-soft: the request survives, only the one slot errors (FR-9, EV-7).
    assert response.status_code == 200
    assets = response.json()["assets"]
    assert assets[failing]["status"] == "error"
    assert assets[failing]["message"], "a failed asset must explain itself"
    for name in ASSET_NAMES:
        if name != failing:
            assert assets[name]["status"] == "ok", f"{name} sank when {failing} failed"

    # Observability: the same failure is named in a log line, tied to the request (NFR-4).
    request_events = _events(entries, "request")
    assert len(request_events) == 1
    correlation_id = request_events[0]["correlation_id"]
    assert correlation_id

    logged = [
        entry
        for entry in _events(entries, "asset")
        if entry["asset"] == failing and entry["status"] == "error"
    ]
    assert logged, f"{failing} failed soft without emitting a log event"
    assert logged[0]["correlation_id"] == correlation_id
    # The three survivors are logged as successes on the same request, so an alert on the error
    # rate per asset can tell "one asset is down" from "the service is down".
    healthy = {e["asset"] for e in _events(entries, "asset") if e["status"] == "ok"}
    assert healthy == set(ASSET_NAMES) - {failing}


# --- Rate limiting in front of the kit (blocker 8 + blocker 5) --------------------------------


def test_a_request_inside_the_rate_limit_still_returns_a_whole_kit() -> None:
    """The limiter must gate requests, not degrade the ones it admits.

    It is a dependency on the same route the orchestrator answers, so an admitted request has to
    come back as the full four-slot kit with its correlation id in the logs — the limiter is
    invisible to everything downstream of it.
    """
    settings = Settings(api_key=TEST_API_KEY, rate_limit_per_minute=5)

    with _client(_ScriptedProvider(), settings) as client, capture_logs() as entries:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert response.status_code == 200
    _assert_full_kit(response.json())

    (request_event,) = _events(entries, "request")
    assert request_event["correlation_id"]
    assert request_event["status_code"] == 200


def test_a_rate_limited_request_is_a_429_that_is_still_logged() -> None:
    """A rejected caller is a fact an operator needs, so the ``429`` gets a request line too.

    The limiter raises out of a dependency, before the route body ever runs — the path where an
    observability middleware most easily loses the request entirely.
    """
    settings = Settings(api_key=TEST_API_KEY, rate_limit_per_minute=1)

    with _client(_ScriptedProvider(), settings) as client, capture_logs() as entries:
        assert client.post("/promokit", json={"event": EVENT}, headers=AUTH).status_code == 200
        rejected = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert rejected.status_code == 429
    assert int(rejected.headers["Retry-After"]) >= 1

    statuses = [entry["status_code"] for entry in _events(entries, "request")]
    assert statuses == [200, 429]
    assert all(entry["correlation_id"] for entry in _events(entries, "request"))


# --- Bounded input, end to end (EV-6, FR-10, blocker 4) ---------------------------------------


@pytest.mark.parametrize(
    ("label", "body"),
    [
        (
            "title over the cap",
            {"event": {"title": "J" * (Settings().max_title_chars + 1), "description": "Jazz."}},
        ),
        (
            "description over the cap",
            {
                "event": {
                    "title": "Jazz Night",
                    "description": "J" * (Settings().max_description_chars + 1),
                }
            },
        ),
        (
            "unsupported platform",
            {
                "event": {"title": "Jazz Night", "description": "Jazz."},
                "options": {"platforms": ["myspace"]},
            },
        ),
        (
            "too many brand-voice examples",
            {
                "event": {"title": "Jazz Night", "description": "Jazz."},
                "options": {
                    "brandVoiceExamples": ["a past post"]
                    * (Settings().max_brand_voice_examples + 1)
                },
            },
        ),
    ],
)
def test_input_over_the_bounds_is_a_structured_400_through_the_real_app(
    label: str, body: dict[str, Any]
) -> None:
    """Phase 1 capped the schema; this is the caller-visible consequence of that cap.

    A bound that surfaces as a ``500`` is worse than no bound — it tells the host nothing and reads
    as a service fault. The status *and* the envelope both matter (EV-6, FR-10).
    """
    with _client(_ScriptedProvider()) as client:
        response = client.post("/promokit", json=body, headers=AUTH)

    assert response.status_code == 400, f"{label}: expected a structured 400, got {response.text}"
    payload = response.json()
    assert payload["error"] == "validation_error"
    assert payload["details"], f"{label}: a 400 must say what was wrong"


def test_an_over_cap_hint_is_rejected_by_regenerate_too() -> None:
    # `regenerate` takes the one free-text field `/promokit` does not — an unbounded steering hint
    # went straight into a prompt at the caller's choosing (blocker 4).
    body = {
        "asset": "social",
        "event": {"title": "Jazz Night", "description": "Jazz."},
        "options": {"tweakHint": "x" * (Settings().max_hint_chars + 1)},
    }

    with _client(_ScriptedProvider()) as client:
        response = client.post("/promokit/regenerate", json=body, headers=AUTH)

    assert response.status_code == 400
    assert response.json()["error"] == "validation_error"


# --- Templates resolve the way the image configures them (blocker 1) --------------------------


@pytest.mark.parametrize(
    ("module_name", "setting", "subdir", "load"),
    [
        ("promokit.generators.email", "email_template_dir", "email", lambda m: m._load_template()),
        (
            "promokit.generators.poster",
            "poster_template_dir",
            "poster",
            lambda m: m._load_template("default"),
        ),
    ],
)
def test_a_generator_loads_its_template_from_the_configured_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    module_name: str,
    setting: str,
    subdir: str,
    load: Any,
) -> None:
    """The regression guard for the email slot failing 100% inside the container.

    Both generators fall back to ``Path(__file__).parents[3] / "templates"`` — a **repo-layout**
    path. Under the image's site-packages install that resolves to a directory which does not
    exist, so the configured path is the only one that works there (checklist blocker 1, which
    calls this out for the poster; email had no configured path at all and so failed soft on every
    live request while the offline suite, running from a checkout where the fallback happens to
    resolve, stayed green).

    Pointing the setting at a directory that is *not* the repo's is what makes this fail if a
    generator goes back to ignoring it — the fallback can no longer supply the answer by accident.
    """
    import importlib

    module = importlib.import_module(module_name)
    template_dir = tmp_path / subdir
    template_dir.mkdir()
    (template_dir / "default.html").write_text("<p>configured</p>", encoding="utf-8")

    monkeypatch.setattr(
        module, "get_settings", lambda: Settings(api_key=TEST_API_KEY, **{setting: template_dir})
    )

    assert module._template_dir() == template_dir
    # Loading through the configured directory too, not just resolving to it: a module-level
    # constant baked at import time is exactly how the email bug got in.
    assert load(module) == "<p>configured</p>"


def test_a_request_inside_the_bounds_is_still_accepted() -> None:
    # The caps must not have narrowed the contract: the largest legal request still works, which is
    # what stops a bound being tightened until it rejects real events.
    body = {
        "event": {
            "title": "J" * Settings().max_title_chars,
            "description": "J" * Settings().max_description_chars,
        },
        "options": {"platforms": list(SUPPORTED_PLATFORMS)},
    }

    with _client(_ScriptedProvider()) as client:
        response = client.post("/promokit", json=body, headers=AUTH)

    assert response.status_code == 200
    assert set(response.json()["assets"]) == set(ASSET_NAMES)
