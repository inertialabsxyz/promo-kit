"""Observability through the real API (NFR-4, NFR-5, NFR-6, EV-14; architecture §10, §11).

The headline case is the regression test for the invisible-failure bug: a generator that fails
soft must produce a log event naming it, not just a ``status:"error"`` string only the caller ever
sees. That silence is how a 100% error rate on one asset stayed hidden (production checklist
blocker 5), so it is asserted end-to-end through ``POST /promokit`` rather than against the
orchestrator in isolation.

Also pinned here is the architecture §11 total-outage contract: promo-kit answers ``200`` with a
partial kit, never ``502`` (see the §11 note amended by this phase).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from structlog.testing import capture_logs

from conftest import TEST_API_KEY
from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.observability import configure_logging
from promokit.providers.llm import Completion, JSONSchema
from promokit.schemas import EventIn, Options

ASSET_NAMES = ("social", "poster", "landing", "email")
AUTH = {"Authorization": f"Bearer {TEST_API_KEY}"}
PROVIDER_KEY = "sk-ant-secret-provider-key"

EVENT = {
    "title": "Jazz Night at the Old Mill",
    "description": "An intimate evening of live jazz beside the river.",
}


@pytest.fixture(autouse=True)
def _reset_logging() -> Any:
    yield
    structlog.reset_defaults()


class _FailingGenerator:
    """Stands in for a real generator and always raises, so its slot must fail soft (FR-9)."""

    def __init__(self, name: str) -> None:
        self.asset = name

    async def generate(self, event: EventIn, options: Options, hint: str | None = None) -> Any:
        raise RuntimeError(f"forced failure in {self.asset}")


class _UnreachableProvider:
    """Every completion fails, as in a total upstream outage (architecture §11)."""

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        raise ConnectionError("provider unreachable")


class _UsageProvider:
    """Well-formed reply plus non-zero usage, so token aggregation has something to sum."""

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        reply = (
            '{"announce": "Jazz Night, 1 August.", "mid": "Tickets going fast.",'
            ' "lastcall": "Last call tonight.", "subject": "Jazz Night",'
            ' "bodyHtml": "<p>Join us.</p>"}'
        )
        return Completion(text=reply, input_tokens=100, output_tokens=25)


@contextmanager
def _client(provider: Any) -> Iterator[TestClient]:
    """An **entered** ``TestClient`` for an app wired to ``provider``.

    Entering matters: it runs the app's lifespan, which starts the process-wide render browser and
    — the part this suite depends on — stops it exactly once. A merely-constructed client skips the
    lifespan and spins a fresh event loop per request, so the shared browser is started lazily on
    one request's loop, never stopped, and the next test to touch it blocks on a dead loop. Same
    reason ``conftest.client`` is entered.
    """
    app: FastAPI = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(api_key=TEST_API_KEY)
    app.dependency_overrides[get_provider] = lambda: provider
    with TestClient(app) as test_client:
        yield test_client


def _events(entries: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [entry for entry in entries if entry.get("event") == name]


# --- The invisible-failure regression (blocker 5, FR-9) ---------------------------------------


@pytest.mark.parametrize("failing", ASSET_NAMES)
def test_a_failing_generator_is_logged_not_only_returned(
    monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    from promokit.generators.base import REGISTRY

    monkeypatch.setattr(
        "promokit.orchestrator.REGISTRY", dict(REGISTRY) | {failing: _FailingGenerator(failing)}
    )

    with _client(_UsageProvider()) as client, capture_logs() as entries:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    # Fail-soft is unchanged: the slot errors, the request still succeeds (FR-9, EV-7).
    assert response.status_code == 200
    assert response.json()["assets"][failing]["status"] == "error"

    # ...and the failure is now visible to someone other than the caller.
    failures = [entry for entry in _events(entries, "asset") if entry["status"] == "error"]
    named = [entry for entry in failures if entry["asset"] == failing]
    assert named, f"{failing} failed soft without emitting a log event"
    assert named[0]["log_level"] == "warning"
    assert named[0]["error_type"] == "RuntimeError"
    assert failing in named[0]["error_message"]
    assert named[0]["correlation_id"]


def test_a_timeout_is_distinguishable_from_a_generator_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from promokit.generators.base import REGISTRY

    class _HangingGenerator:
        asset = "landing"

        async def generate(self, event: EventIn, options: Options, hint: str | None = None) -> Any:
            await asyncio.sleep(10)

    monkeypatch.setattr(
        "promokit.orchestrator.REGISTRY", dict(REGISTRY) | {"landing": _HangingGenerator()}
    )
    monkeypatch.setattr(
        "promokit.orchestrator.get_settings",
        lambda: Settings(api_key=TEST_API_KEY, asset_timeout_seconds=0.05),
    )

    with _client(_UsageProvider()) as client, capture_logs() as entries:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert response.status_code == 200
    landing = [entry for entry in _events(entries, "asset") if entry["asset"] == "landing"]
    assert landing[0]["status"] == "error"
    assert landing[0]["error_type"] == "timeout"


# --- One request line, one line per asset, one correlation id (NFR-4) -------------------------


def test_one_request_event_and_one_event_per_asset_share_a_correlation_id() -> None:
    with _client(_UsageProvider()) as client, capture_logs() as entries:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert response.status_code == 200
    requests = _events(entries, "request")
    assets = _events(entries, "asset")

    assert len(requests) == 1
    assert {entry["asset"] for entry in assets} == set(ASSET_NAMES)
    assert requests[0]["method"] == "POST"
    assert requests[0]["path"] == "/promokit"
    assert requests[0]["status_code"] == 200
    assert requests[0]["duration_ms"] >= 0

    correlation_ids = {entry["correlation_id"] for entry in requests + assets}
    assert len(correlation_ids) == 1
    assert correlation_ids != {""}


def test_inbound_request_id_header_is_adopted_as_the_correlation_id() -> None:
    """The host's own request id spans both services (NFR-4, architecture §11).

    ``observability.new_correlation_id`` always accepted an inbound ``X-Request-ID`` (bounds and
    charset proved in ``tests/unit/test_observability.py``), but the middleware called it with no
    arguments while ``app.py`` was frozen, so the header could not reach it. The integration phase
    wired it through; this is the assertion that keeps it wired.
    """
    with _client(_UsageProvider()) as client, capture_logs() as entries:
        client.post(
            "/promokit",
            json={"event": EVENT},
            headers=AUTH | {"X-Request-ID": "host-trace-99"},
        )

    request_event = _events(entries, "request")[0]
    assert request_event["correlation_id"] == "host-trace-99"
    # Every asset line ties back to the host's id too, which is the point of adopting it.
    assert {e["correlation_id"] for e in _events(entries, "asset")} == {"host-trace-99"}


def test_a_malformed_inbound_request_id_is_replaced_rather_than_trusted() -> None:
    """The header is untrusted input: an over-long or out-of-charset id is bounded away."""
    with _client(_UsageProvider()) as client, capture_logs() as entries:
        client.post(
            "/promokit",
            json={"event": EVENT},
            headers=AUTH | {"X-Request-ID": "a" * 200},
        )

    correlation_id = _events(entries, "request")[0]["correlation_id"]
    assert correlation_id
    assert correlation_id != "a" * 200
    assert len(correlation_id) <= 128


def test_each_request_gets_its_own_correlation_id() -> None:
    with _client(_UsageProvider()) as client, capture_logs() as entries:
        client.post("/promokit", json={"event": EVENT}, headers=AUTH)
        client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    ids = [entry["correlation_id"] for entry in _events(entries, "request")]
    assert len(ids) == 2
    assert ids[0] != ids[1]


# --- Token aggregation per request (NFR-5, EV-14) ---------------------------------------------


def test_request_event_aggregates_token_usage_across_every_provider_call() -> None:
    with _client(_UsageProvider()) as client, capture_logs() as entries:
        client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    (request_event,) = _events(entries, "request")
    asset_events = _events(entries, "asset")

    assert request_event["input_tokens"] == sum(e["input_tokens"] for e in asset_events)
    assert request_event["output_tokens"] == sum(e["output_tokens"] for e in asset_events)
    # The LLM-backed assets carry the usage; the request line is their sum, and it is non-zero.
    assert request_event["input_tokens"] > 0
    assert {e["asset"] for e in asset_events if e["input_tokens"] > 0} <= {"social", "email"}


def test_regenerate_also_accounts_for_its_tokens() -> None:
    with _client(_UsageProvider()) as client, capture_logs() as entries:
        response = client.post(
            "/promokit/regenerate",
            json={"asset": "social", "event": EVENT, "options": {"tweakHint": "more playful"}},
            headers=AUTH,
        )

    assert response.status_code == 200
    (request_event,) = _events(entries, "request")
    assert request_event["input_tokens"] > 0


# --- Architecture §11 total-outage contract ---------------------------------------------------


def test_total_provider_outage_returns_200_with_a_partial_kit() -> None:
    # §11 originally described a 502. FR-9 is the stronger requirement and a partial kit is more
    # useful to the host than an error, so the fail-soft 200 is the contract; §11 is amended to
    # match. This test is what stops the 502 being reintroduced by accident.
    with _client(_UnreachableProvider()) as client, capture_logs() as entries:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert response.status_code == 200
    assets = response.json()["assets"]
    assert assets["social"]["status"] == "error"
    assert assets["email"]["status"] == "error"
    # The deterministic assets need no provider, so an outage still yields usable output.
    assert assets["landing"]["status"] == "ok"

    failures = {e["asset"] for e in _events(entries, "asset") if e["status"] == "error"}
    assert {"social", "email"} <= failures
    assert _events(entries, "request")[0]["status_code"] == 200


def test_every_generator_failing_still_returns_200_and_four_error_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "promokit.orchestrator.REGISTRY",
        {name: _FailingGenerator(name) for name in ASSET_NAMES},
    )

    with _client(_UnreachableProvider()) as client, capture_logs() as entries:
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)

    assert response.status_code == 200, "architecture §11's 502 is not the contract; FR-9 is"
    assets = response.json()["assets"]
    assert all(assets[name]["status"] == "error" for name in ASSET_NAMES)
    # All four failures are logged — the outage is visible even though the response is a 200.
    assert len([e for e in _events(entries, "asset") if e["status"] == "error"]) == 4


# --- Nothing sensitive reaches the logs (NFR-6, architecture §10) ------------------------------


def test_no_api_key_and_no_event_free_text_in_real_request_logs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with _client(_UsageProvider()) as client:
        # Configured *inside* the entered client: the app's lifespan calls configure_logging with
        # the process Settings, so reconfiguring afterwards is what makes the redactor be built
        # from this test's known keys rather than the environment's.
        configure_logging(
            Settings(
                api_key=SecretStr(TEST_API_KEY),
                anthropic_api_key=SecretStr(PROVIDER_KEY),
                log_json=True,
                log_level="INFO",
            )
        )
        capsys.readouterr()  # discard anything the lifespan already emitted
        response = client.post("/promokit", json={"event": EVENT}, headers=AUTH)
    out = capsys.readouterr().out

    assert response.status_code == 200
    assert out, "the request produced no log output at all"
    assert PROVIDER_KEY not in out
    assert TEST_API_KEY not in out
    assert "Bearer" not in out
    # Event free-text is scrubbed per architecture §10.
    assert "Old Mill" not in out
    assert "live jazz" not in out
