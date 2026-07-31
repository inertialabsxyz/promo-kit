"""EV-6 — Input validation (FR-10).

Malformed or incomplete requests must return a structured ``400`` ``{error, details}`` — never a
``500``. Runs offline; generators are stubbed but validation rejects before they are ever reached.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from promokit.config import Settings

LIMITS = Settings()
_OK_EVENT = {"title": "ok", "description": "ok"}

MALFORMED_BODIES: list[dict[str, object]] = [
    {},  # no event at all
    {"event": {}},  # empty event
    {"event": {"title": "Only a title"}},  # missing description
    {"event": {"description": "Only a description"}},  # missing title
    {"event": {"title": 123, "description": "wrong title type"}},  # title not a string
    {"event": "not-an-object"},  # event wrong type
    {"event": {"title": "ok", "description": "ok"}, "options": {"platforms": "should-be-list"}},
    # Over-cap free text (architecture §10) — a bound is a validation failure, not a 500.
    {"event": {**_OK_EVENT, "title": "a" * (LIMITS.max_title_chars + 1)}},
    {"event": {**_OK_EVENT, "description": "a" * (LIMITS.max_description_chars + 1)}},
    {"event": {**_OK_EVENT, "venue": "a" * (LIMITS.max_short_field_chars + 1)}},
    # Off-allowlist and over-length platform lists — the amplification vector.
    {"event": _OK_EVENT, "options": {"platforms": ["nonsense"]}},
    {"event": _OK_EVENT, "options": {"platforms": ["instagram"] * (LIMITS.max_platforms + 1)}},
    # Brand-voice examples, by count and by per-entry length.
    {
        "event": _OK_EVENT,
        "options": {"brandVoiceExamples": ["a"] * (LIMITS.max_brand_voice_examples + 1)},
    },
    {
        "event": _OK_EVENT,
        "options": {"brandVoiceExamples": ["a" * (LIMITS.max_brand_voice_chars + 1)]},
    },
]


@pytest.mark.parametrize("body", MALFORMED_BODIES)
def test_malformed_request_is_structured_400_never_500(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, object]
) -> None:
    resp = client.post("/promokit", json=body, headers=auth_headers)
    assert resp.status_code == 400, f"expected 400 for {body!r}, got {resp.status_code}"
    payload = resp.json()
    assert payload["error"] == "validation_error"
    assert payload["details"], "structured 400 must carry validation details"


def test_regenerate_bad_asset_name_is_400(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post(
        "/promokit/regenerate",
        json={"asset": "banner", "event": {"title": "T", "description": "D"}},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "validation_error"


def test_over_cap_hint_on_regenerate_is_400(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.post(
        "/promokit/regenerate",
        json={
            "asset": "social",
            "event": _OK_EVENT,
            "options": {"tweakHint": "a" * (LIMITS.max_hint_chars + 1)},
        },
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "validation_error"


def test_input_at_the_cap_is_accepted(client: TestClient, auth_headers: dict[str, str]) -> None:
    # The bounds reject one character over the cap and not one under it — a cap that rejected
    # legitimate input would silently truncate the golden set and invalidate every cassette.
    resp = client.post(
        "/promokit",
        json={
            "event": {
                "title": "a" * LIMITS.max_title_chars,
                "description": "a" * LIMITS.max_description_chars,
                "venue": "a" * LIMITS.max_short_field_chars,
            },
            "options": {"platforms": ["instagram", "x"]},
        },
        headers=auth_headers,
    )
    assert resp.status_code == 200


def test_valid_request_is_not_rejected(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post(
        "/promokit",
        json={"event": {"title": "Jazz Night", "description": "Live jazz."}},
        headers=auth_headers,
    )
    assert resp.status_code == 200
