"""Unit tests for the landing generator's pure helpers and deterministic base path (FR-4, EV-3).

These exercise JSON-LD assembly, meta title/description construction, and body HTML escaping with
no network and no LLM — the base path must be fully deterministic and offline.
"""

from __future__ import annotations

import pytest

from promokit.generators.landing import (
    LandingGenerator,
    build_body_html,
    build_event_jsonld,
    build_meta_description,
    build_meta_title,
)
from promokit.schemas import EventIn, Options

# --- build_event_jsonld -----------------------------------------------------------------------


def test_jsonld_includes_required_event_properties() -> None:
    ld = build_event_jsonld(title="Jazz Night", start="2026-08-01T19:00", venue="Main Hall")
    assert ld["@context"] == "https://schema.org"
    assert ld["@type"] == "Event"
    assert ld["name"] == "Jazz Night"
    assert ld["startDate"] == "2026-08-01T19:00"
    assert ld["location"] == {"@type": "Place", "name": "Main Hall"}


def test_jsonld_omits_startdate_and_location_when_inputs_missing() -> None:
    ld = build_event_jsonld(title="Rolling Book Swap")
    assert ld["name"] == "Rolling Book Swap"
    assert "startDate" not in ld
    assert "location" not in ld
    assert "offers" not in ld
    assert "image" not in ld


def test_jsonld_includes_image_and_offers_only_from_present_fields() -> None:
    ld = build_event_jsonld(
        title="Gala",
        image="https://example.org/g.jpg",
        price="£15",
        description="A grand evening.",
    )
    assert ld["image"] == "https://example.org/g.jpg"
    assert ld["offers"] == {"@type": "Offer", "price": "£15"}
    assert ld["description"] == "A grand evening."


def test_jsonld_offers_carries_the_ticket_address_unchanged() -> None:
    url = "https://tickets.example.org/e/42?ref=a&b=c#buy"
    ld = build_event_jsonld(title="Gala", price="£15", ticket_url=url)
    assert ld["offers"] == {"@type": "Offer", "price": "£15", "url": url}


def test_jsonld_offers_has_only_the_url_when_there_is_no_price() -> None:
    # No price was given, so none is invented (EV-8): the offer carries the address alone.
    ld = build_event_jsonld(title="Gala", ticket_url="https://tickets.example.org/e/42")
    assert ld["offers"] == {"@type": "Offer", "url": "https://tickets.example.org/e/42"}


@pytest.mark.parametrize("ticket_url", [None, "", "   "])
def test_jsonld_offers_has_no_url_without_a_ticket_address(ticket_url: str | None) -> None:
    ld = build_event_jsonld(title="Gala", price="£15", ticket_url=ticket_url)
    assert ld["offers"] == {"@type": "Offer", "price": "£15"}
    assert "offers" not in build_event_jsonld(title="Gala", ticket_url=ticket_url)


def test_jsonld_never_invents_missing_facts() -> None:
    # Empty/whitespace optional fields must not create empty properties.
    ld = build_event_jsonld(title="Yoga", start="", venue="   ", price="")
    assert set(ld) == {"@context", "@type", "name"}


# --- meta title / description -----------------------------------------------------------------


def test_meta_title_appends_category() -> None:
    assert build_meta_title("Jazz Night", "Music") == "Jazz Night | Music"


def test_meta_title_without_category_is_just_the_title() -> None:
    assert build_meta_title("Community Litter Pick") == "Community Litter Pick"


def test_meta_title_truncates_overly_long_title() -> None:
    long_title = "The Extraordinarily Long and Rather Overly Descriptive Annual Autumn Gathering"
    result = build_meta_title(long_title, "Community")
    assert len(result) <= 60
    assert result.endswith("…")


def test_meta_description_combines_category_and_date() -> None:
    result = build_meta_description("Jazz Night", "Music", "2026-08-01T19:00:00+01:00")
    assert result.startswith("Jazz Night — ")
    assert "Music event on 1 August 2026" in result


def test_meta_description_degrades_when_optional_fields_missing() -> None:
    assert build_meta_description("Rolling Book Swap") == "Rolling Book Swap."


def test_meta_description_date_only() -> None:
    result = build_meta_description("Sunrise Yoga", None, "2026-06-21T06:30:00+01:00")
    assert "Event on 21 June 2026" in result


# --- generic categories (issue #37) -----------------------------------------------------------
# The ticket system sends one of `event`, `workshop`, `other`. A generic word must not be repeated
# ("event event") or shown as a suffix ("| other"); a specific category keeps the old text.


@pytest.mark.parametrize("category", ["event", "Event", " EVENT ", "other", "Other"])
def test_meta_description_does_not_repeat_a_generic_category(category: str) -> None:
    result = build_meta_description("Xmas in Bullas", category, "2026-12-25")
    assert result == "Xmas in Bullas — Event on 25 December 2026."


@pytest.mark.parametrize("category", ["event", "other"])
def test_meta_description_generic_category_without_date_is_just_the_title(category: str) -> None:
    assert build_meta_description("Xmas in Bullas", category) == "Xmas in Bullas."


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("workshop", "Xmas in Bullas — workshop event on 25 December 2026."),
        ("Concert", "Xmas in Bullas — Concert event on 25 December 2026."),
    ],
)
def test_meta_description_keeps_a_specific_category(category: str, expected: str) -> None:
    assert build_meta_description("Xmas in Bullas", category, "2026-12-25") == expected


@pytest.mark.parametrize("category", ["event", "Event", "other"])
def test_meta_title_omits_a_generic_category(category: str) -> None:
    assert build_meta_title("Xmas in Bullas", category) == "Xmas in Bullas"


@pytest.mark.parametrize("category", ["workshop", "Concert"])
def test_meta_title_keeps_a_specific_category(category: str) -> None:
    assert build_meta_title("Xmas in Bullas", category) == f"Xmas in Bullas | {category}"


@pytest.mark.asyncio
async def test_generate_with_generic_category_reads_correctly() -> None:
    event = EventIn(
        title="Xmas in Bullas",
        description="A day of music and food.",
        category="event",
        eventDate="2026-12-25",
    )
    asset = await LandingGenerator().generate(event, Options())
    assert asset.metaTitle == "Xmas in Bullas"
    assert asset.metaDescription == "Xmas in Bullas — Event on 25 December 2026."


# --- body HTML --------------------------------------------------------------------------------


def test_body_html_wraps_title_and_paragraphs() -> None:
    html_out = build_body_html("Jazz Night", "First line.\nSecond line.")
    assert html_out.startswith("<h1>Jazz Night</h1>")
    assert "<p>First line.</p>" in html_out
    assert "<p>Second line.</p>" in html_out


def test_body_html_escapes_special_characters() -> None:
    html_out = build_body_html('Gilbert & Sullivan: "The Mikado"', "Family & friends discounts.")
    assert "&amp;" in html_out
    assert "&quot;" in html_out
    assert "<script>" not in html_out


# --- generator base path ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_base_path_returns_full_asset_without_provider() -> None:
    event = EventIn(
        title="Jazz Night at the Old Mill",
        description="An intimate evening of live jazz.",
        category="Music",
        eventDate="2026-08-01T19:00:00+01:00",
        venue="The Old Mill",
        price="£15",
        imageUrl="https://example.org/j.jpg",
    )
    asset = await LandingGenerator().generate(event, Options())
    assert asset.status == "ok"
    assert asset.metaTitle
    assert asset.metaDescription
    assert asset.bodyHtml and asset.bodyHtml.startswith("<h1>")
    assert asset.jsonLd is not None
    assert asset.jsonLd["@type"] == "Event"
    assert asset.jsonLd["name"] == "Jazz Night at the Old Mill"
    assert asset.jsonLd["startDate"] == "2026-08-01T19:00:00+01:00"
    assert asset.jsonLd["location"]["name"] == "The Old Mill"
    assert asset.jsonLd["offers"]["price"] == "£15"


@pytest.mark.asyncio
async def test_generate_puts_ticket_url_in_offers_and_changes_nothing_else() -> None:
    base = {
        "title": "Jazz Night at the Old Mill",
        "description": "An intimate evening of live jazz.",
        "category": "Music",
        "eventDate": "2026-08-01T19:00:00+01:00",
        "venue": "The Old Mill",
        "price": "£15",
    }
    url = "https://tickets.example.org/jazz-night"
    without = await LandingGenerator().generate(EventIn(**base), Options())
    with_url = await LandingGenerator().generate(EventIn(**base, ticketUrl=url), Options())

    assert without.jsonLd is not None and with_url.jsonLd is not None
    assert "url" not in without.jsonLd["offers"]
    assert with_url.jsonLd["offers"] == {"@type": "Offer", "price": "£15", "url": url}

    # The address touches `offers.url` only: every other field equals the no-address output.
    expected = without.model_dump()
    expected["jsonLd"]["offers"]["url"] = url
    assert with_url.model_dump() == expected


@pytest.mark.asyncio
async def test_generate_minimal_event_omits_absent_jsonld_properties() -> None:
    event = EventIn(title="Community Litter Pick", description="Join neighbours for a tidy-up.")
    asset = await LandingGenerator().generate(event, Options())
    assert asset.status == "ok"
    assert asset.jsonLd is not None
    assert asset.jsonLd["name"] == "Community Litter Pick"
    assert "startDate" not in asset.jsonLd
    assert "location" not in asset.jsonLd
