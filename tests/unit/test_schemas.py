"""Unit tests for the frozen request/response contracts (schemas.py)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from promokit.schemas import EventIn, Options, PromoKitRequest, RegenerateRequest, SocialAsset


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
