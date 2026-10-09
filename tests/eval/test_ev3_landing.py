"""EV-3 — Landing structured data (FR-4).

Over the golden set, the landing generator must emit valid schema.org ``Event`` JSON-LD with the
required properties present: ``name`` always, ``startDate`` when the event has a date, ``location``
when it has a venue — and never a fabricated value (EV-8). The deterministic base path needs no
provider, so EV-3 runs fully offline with no cassettes.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from promokit.generators.landing import POLISH_ENV, LandingGenerator
from promokit.providers import CassetteLLMProvider, use_provider
from promokit.schemas import EventIn, Options

GOLDEN_PATH = Path(__file__).parent / "golden" / "events.json"
CASSETTE_DIR = Path(__file__).parent / "cassettes" / "landing"
GOLDEN: list[dict[str, Any]] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
GOLDEN_IDS = [record["id"] for record in GOLDEN]


def _landing(event_data: dict[str, Any]) -> Any:
    event = EventIn(**event_data)
    return asyncio.run(LandingGenerator().generate(event, Options()))


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_landing_emits_valid_event_jsonld(record: dict[str, Any]) -> None:
    event_data = record["event"]
    asset = _landing(event_data)

    assert asset.status == "ok"
    ld = asset.jsonLd
    assert ld is not None, "landing must always carry JSON-LD"

    # schema.org Event shell.
    assert ld["@context"] == "https://schema.org"
    assert ld["@type"] == "Event"

    # name is required and grounded in the input title.
    assert ld["name"] == event_data["title"]

    # startDate / location present exactly when the corresponding inputs exist (EV-3), grounded.
    if event_data.get("eventDate"):
        assert ld["startDate"] == event_data["eventDate"]
    else:
        assert "startDate" not in ld

    if event_data.get("venue"):
        assert ld["location"]["@type"] == "Place"
        assert ld["location"]["name"] == event_data["venue"]
    else:
        assert "location" not in ld

    # offers only from a real price — never invented (EV-8).
    if event_data.get("price"):
        assert ld["offers"]["price"] == event_data["price"]
    else:
        assert "offers" not in ld


TICKET_URL = "https://tickets.example.org/e/42?ref=promo&lang=en"


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_landing_offers_url_is_the_ticket_address(record: dict[str, Any]) -> None:
    """A ticket address reaches ``offers.url`` unchanged and changes nothing else (FR-4, EV-8).
    The golden events have no ``ticketUrl``, so the base output is the output of today."""
    event_data = record["event"]
    base = _landing(event_data)
    with_url = _landing({**event_data, "ticketUrl": TICKET_URL})

    assert "url" not in (base.jsonLd.get("offers") or {})
    assert with_url.jsonLd["offers"]["@type"] == "Offer"
    assert with_url.jsonLd["offers"]["url"] == TICKET_URL
    # No price is invented for an event that has only an address.
    assert ("price" in with_url.jsonLd["offers"]) == bool(event_data.get("price"))

    expected = base.model_dump()
    expected["jsonLd"].setdefault("offers", {"@type": "Offer"})["url"] = TICKET_URL
    assert with_url.model_dump() == expected


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_landing_meta_and_body_present(record: dict[str, Any]) -> None:
    asset = _landing(record["event"])
    assert asset.metaTitle
    assert asset.metaDescription
    assert asset.bodyHtml and asset.bodyHtml.startswith("<h1>")


def test_optional_llm_polish_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Optional body-copy polish through a replayed cassette. Skips cleanly until a human records
    a cassette under ``tests/eval/cassettes/landing/`` — recording is deferred, never faked here."""
    cassettes = sorted(CASSETTE_DIR.glob("*.json")) if CASSETTE_DIR.exists() else []
    if not cassettes:
        pytest.skip("no landing cassettes recorded; optional-polish path deferred to a human pass")

    monkeypatch.setenv(POLISH_ENV, "1")
    provider = CassetteLLMProvider(
        cassette_dir=CASSETTE_DIR, model="claude-sonnet-4-6", temperature=0.0
    )
    event = EventIn(**GOLDEN[0]["event"])

    async def _run() -> Any:
        with use_provider(provider):
            return await LandingGenerator().generate(event, Options(), hint="warmer, more inviting")

    asset = asyncio.run(_run())
    assert asset.status == "ok"
    assert asset.bodyHtml and asset.bodyHtml.startswith("<h1>")
    # Fact grounding survives the polish: the title still appears verbatim (EV-8).
    assert GOLDEN[0]["event"]["title"] in asset.bodyHtml
