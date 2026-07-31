"""EV-1 — Structured output (FR-6).

The cross-asset eval: over the whole golden set, one ``POST /promokit`` must return **all four**
slots at once, each with well-formed, individually addressable fields — not one opaque blob, and
not one asset checked in isolation. EV-2/3/4/5 each own a single asset's semantics; EV-1 owns the
whole-kit contract that the host renders editable fields from (architecture §5).

Every LLM-backed slot replays committed cassettes through the whole-kit provider, so the eval is
deterministic and fully offline. A missing cassette is a deliberate hard error — replay never
falls back to the network — so this eval is RED until Phase 2a's social and Phase 2b's email
cassettes are recorded and committed under ``tests/eval/cassettes/<asset>/``. That failure is the
prompt-drift signal (requirements §12); do not weaken the eval to make it pass.

Runs under ``make test-eval`` (the pre-PR gate), never under ``make check``.
"""

from __future__ import annotations

import base64
import json
import struct
from collections.abc import Iterator
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import TEST_API_KEY, KitCassetteProvider
from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.generators.poster import POSTER_HEIGHT, POSTER_WIDTH
from promokit.schemas import PromoKitResponse

CHROMIUM_SKIP = "Chromium not installed — run `uv run playwright install chromium` (make install)"

GOLDEN_PATH = Path(__file__).parent / "golden" / "events.json"
GOLDEN: list[dict[str, Any]] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
GOLDEN_IDS = [record["id"] for record in GOLDEN]

PLATFORMS = ["instagram", "x"]
CADENCES = ["announce", "mid", "lastcall"]


def _chromium_ready() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            pw.chromium.launch().close()
        return True
    except Exception:
        return False


# The poster slot is one of the four EV-1 checks, so the whole-kit eval needs a browser.
pytestmark = pytest.mark.skipif(not _chromium_ready(), reason=CHROMIUM_SKIP)


class _ParseCheck(HTMLParser):
    def error(self, message: str) -> None:  # pragma: no cover - HTMLParser rarely calls this
        raise ValueError(message)


def _assert_parseable_html(markup: str, where: str) -> None:
    try:
        _ParseCheck().feed(markup)
    except ValueError as exc:  # pragma: no cover - only on malformed generated markup
        pytest.fail(f"{where}: body is not parseable HTML ({exc})")


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


@pytest.fixture
def kit_client(kit_cassette_provider: KitCassetteProvider) -> Iterator[TestClient]:
    """The live app wired to whole-kit cassette replay — the real fan-out, no network.

    Entered rather than merely constructed, so the app's lifespan runs: the poster slot renders on
    the shared browser the lifespan starts, and closes it again when the client goes away.
    """
    app: FastAPI = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(api_key=TEST_API_KEY)
    app.dependency_overrides[get_provider] = lambda: kit_cassette_provider
    with TestClient(app) as client:
        yield client


def _assert_social_addressable(slot: dict[str, Any], where: str) -> None:
    assert slot["status"] == "ok", f"{where}/social: {slot.get('message')!r}"
    variants = slot["variants"]
    assert variants, f"{where}/social: no variants returned"
    for variant in variants:
        assert set(variant) == {"variant", "platform", "text"}, f"{where}/social: unexpected fields"
        assert variant["variant"] in CADENCES, f"{where}/social: bad cadence {variant['variant']!r}"
        assert variant["platform"] in PLATFORMS, f"{where}/social: bad platform"
        assert isinstance(variant["text"], str) and variant["text"].strip(), (
            f"{where}/social: empty text for {variant['platform']}/{variant['variant']}"
        )
    # Every cadence is individually addressable for every requested platform (FR-2 cadence × FR-6).
    got = {(v["platform"], v["variant"]) for v in variants}
    assert got == {(p, c) for p in PLATFORMS for c in CADENCES}, f"{where}/social: cadence gaps"


def _assert_poster_addressable(slot: dict[str, Any], where: str) -> None:
    assert slot["status"] == "ok", f"{where}/poster: {slot.get('message')!r}"
    assert slot["templateId"], f"{where}/poster: no templateId to address the template by"
    image_url = slot["imageUrl"]
    assert isinstance(image_url, str) and image_url.startswith("data:image/png;base64,"), (
        f"{where}/poster: imageUrl is not an inline PNG data URL"
    )
    png = base64.b64decode(image_url.split(",", 1)[1])
    assert _png_size(png) == (POSTER_WIDTH, POSTER_HEIGHT), f"{where}/poster: wrong dimensions"


def _assert_landing_addressable(slot: dict[str, Any], where: str) -> None:
    assert slot["status"] == "ok", f"{where}/landing: {slot.get('message')!r}"
    for field in ("metaTitle", "metaDescription", "bodyHtml"):
        value = slot[field]
        assert isinstance(value, str) and value.strip(), f"{where}/landing: empty {field}"
    _assert_parseable_html(slot["bodyHtml"], f"{where}/landing")
    json_ld = slot["jsonLd"]
    assert isinstance(json_ld, dict), f"{where}/landing: jsonLd must be a structured object"
    assert json_ld["@context"] == "https://schema.org"
    assert json_ld["@type"] == "Event"
    assert json_ld["name"], f"{where}/landing: JSON-LD has no name"


def _assert_email_addressable(slot: dict[str, Any], where: str) -> None:
    assert slot["status"] == "ok", f"{where}/email: {slot.get('message')!r}"
    assert isinstance(slot["subject"], str) and slot["subject"].strip(), f"{where}/email: subject"
    body = slot["bodyHtml"]
    assert isinstance(body, str) and body.strip(), f"{where}/email: empty bodyHtml"
    _assert_parseable_html(body, f"{where}/email")


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_ev1_whole_kit_returns_addressable_fields_for_all_four_assets(
    kit_client: TestClient, record: dict[str, Any]
) -> None:
    where = record["id"]
    response = kit_client.post(
        "/promokit",
        json={"event": record["event"], "options": {"platforms": PLATFORMS}},
        headers={"Authorization": f"Bearer {TEST_API_KEY}"},
    )
    assert response.status_code == 200, f"{where}: {response.text}"
    body = response.json()

    # Whole-kit envelope: exactly the four documented slots, plus a parseable timestamp (§5).
    assert set(body["assets"]) == {"social", "poster", "landing", "email"}, f"{where}: slot set"
    datetime.fromisoformat(body["generatedAt"])

    assets = body["assets"]
    _assert_social_addressable(assets["social"], where)
    _assert_poster_addressable(assets["poster"], where)
    _assert_landing_addressable(assets["landing"], where)
    _assert_email_addressable(assets["email"], where)

    # Well-formed against the frozen response contract, not merely "some JSON" (FR-6).
    PromoKitResponse.model_validate(body)
