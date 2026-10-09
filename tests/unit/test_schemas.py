"""Unit tests for the frozen request/response contracts (schemas.py)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from promokit.config import Settings
from promokit.schemas import (
    SUPPORTED_PLATFORMS,
    EventIn,
    Options,
    PromoKitRequest,
    RegenerateOptions,
    RegenerateRequest,
    SocialAsset,
)

LIMITS = Settings()


def test_event_requires_title_and_description() -> None:
    with pytest.raises(ValidationError):
        EventIn(description="no title")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        EventIn(title="no description")  # type: ignore[call-arg]


def test_event_optional_fields_default_to_none() -> None:
    event = EventIn(title="T", description="D")
    assert event.imageUrl is None
    assert event.eventDate is None
    assert event.venue is None
    assert event.price is None
    assert event.ticketUrl is None


def test_event_accepts_ticket_url_unchanged() -> None:
    url = "https://tickets.example.org/e/42?ref=a&b=c"
    assert EventIn(title="T", description="D", ticketUrl=url).ticketUrl == url


def test_event_still_accepts_unknown_fields() -> None:
    # promo-tor may send a field before promo-kit knows it; the request must stay valid.
    event = EventIn(title="T", description="D", futureField="x")  # type: ignore[call-arg]
    assert event.title == "T"


def test_options_defaults_to_instagram_and_x() -> None:
    assert Options().platforms == ["instagram", "x"]
    assert Options().brandVoiceExamples == []


def test_options_default_is_not_shared_between_instances() -> None:
    a = Options()
    a.platforms.append("linkedin")
    assert Options().platforms == ["instagram", "x"]


def test_promokit_request_supplies_default_options() -> None:
    request = PromoKitRequest(event=EventIn(title="T", description="D"))
    assert request.options.platforms == ["instagram", "x"]


def test_regenerate_request_carries_tweak_hint() -> None:
    request = RegenerateRequest(
        asset="social",
        event=EventIn(title="T", description="D"),
        options={"tweakHint": "more playful"},  # type: ignore[arg-type]
    )
    assert request.options.tweakHint == "more playful"


def test_regenerate_rejects_unknown_asset() -> None:
    with pytest.raises(ValidationError):
        RegenerateRequest(asset="banner", event=EventIn(title="T", description="D"))  # type: ignore[arg-type]


def test_asset_status_is_constrained() -> None:
    with pytest.raises(ValidationError):
        SocialAsset(status="maybe")  # type: ignore[arg-type]


# --- Input bounds (architecture §10, checklist blocker 4) ------------------------------------
# Every free-text field is capped so a megabyte of caller-supplied text cannot reach the prompt
# at the service's cost. Each case asserts the cap accepts its exact length and rejects one more.

SHORT_FIELDS = ("imageUrl", "category", "eventDate", "venue", "price", "ticketUrl")


def _event(**overrides: Any) -> dict[str, Any]:
    return {"title": "T", "description": "D", **overrides}


@pytest.mark.parametrize(
    ("field", "cap"),
    [
        ("title", LIMITS.max_title_chars),
        ("description", LIMITS.max_description_chars),
        *[(name, LIMITS.max_short_field_chars) for name in SHORT_FIELDS],
    ],
)
def test_event_text_fields_are_capped(field: str, cap: int) -> None:
    EventIn(**_event(**{field: "a" * cap}))
    with pytest.raises(ValidationError):
        EventIn(**_event(**{field: "a" * (cap + 1)}))


def test_tweak_hint_is_capped() -> None:
    cap = LIMITS.max_hint_chars
    assert RegenerateOptions(tweakHint="a" * cap).tweakHint is not None
    with pytest.raises(ValidationError):
        RegenerateOptions(tweakHint="a" * (cap + 1))


def test_brand_voice_examples_are_capped_by_count_and_length() -> None:
    count, chars = LIMITS.max_brand_voice_examples, LIMITS.max_brand_voice_chars
    Options(brandVoiceExamples=["a" * chars] * count)
    with pytest.raises(ValidationError):
        Options(brandVoiceExamples=["a"] * (count + 1))
    with pytest.raises(ValidationError):
        Options(brandVoiceExamples=["a" * (chars + 1)])


@pytest.mark.parametrize("platform", SUPPORTED_PLATFORMS)
def test_platform_allowlist_accepts_supported_platforms(platform: str) -> None:
    assert Options(platforms=[platform]).platforms == [platform]


@pytest.mark.parametrize("platform", ["linkedin", "Instagram", "", "x " * 100])
def test_platform_allowlist_rejects_everything_else(platform: str) -> None:
    # `social.limit_for()` falls back to a permissive limit for unknown names, so an arbitrary
    # platform string was an unbounded caption and one extra LLM call — the cheapest amplification
    # vector in the service. It must be rejected at the boundary, not absorbed by the generator.
    with pytest.raises(ValidationError):
        Options(platforms=[platform])


def test_platform_list_length_is_capped() -> None:
    cap = LIMITS.max_platforms
    with pytest.raises(ValidationError):
        Options(platforms=["instagram"] * (cap + 1))


def test_regenerate_options_share_the_platform_allowlist() -> None:
    with pytest.raises(ValidationError):
        RegenerateOptions(platforms=["nonsense"])


def test_every_cap_clears_the_frozen_golden_set(golden_events: list[dict[str, Any]]) -> None:
    # The hard constraint on this contract change: cassette keys are a SHA-256 of the prompt, so a
    # cap that truncated any golden event would silently invalidate its recording. Every golden
    # event must therefore validate unchanged — this is what keeps `make test-eval` at 177 passed.
    for record in golden_events:
        EventIn(**record["event"])
