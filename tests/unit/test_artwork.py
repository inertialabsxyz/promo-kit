"""Unit tests for the poster's procedural hero artwork (FR-3, §12 determinism, D2/EV-8).

Pure and fast — no browser, no network. What is worth asserting here is everything the rendered
PNG cannot cheaply tell you: that the artwork is a *function* of the event, that it differs when
the event differs, that no event text leaks into the markup, and that no palette in the table is
illegible.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from promokit.generators.artwork import (
    PALETTES,
    Palette,
    build_artwork_svg,
    build_theme_css,
    palette_for,
)
from promokit.schemas import EventIn

GOLDEN_PATH = Path(__file__).parents[1] / "eval" / "golden" / "events.json"

JAZZ = EventIn(
    title="Jazz Night at the Old Mill",
    description="An intimate evening of live jazz.",
    category="Music",
    eventDate="2026-08-01T19:00:00+01:00",
    venue="The Old Mill, Riverside Hall",
    price="£15",
)


def _golden_events() -> list[dict[str, Any]]:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


# --- Determinism (§12) ------------------------------------------------------------------------


def test_the_same_event_yields_byte_identical_artwork() -> None:
    assert build_artwork_svg(JAZZ) == build_artwork_svg(JAZZ)


def test_the_same_event_yields_byte_identical_artwork_from_a_separate_instance() -> None:
    # Rebuilt from the same field values rather than reused, so this fails if anything about the
    # model instance (identity, `id()`, a builtin `hash()`) leaks into the seed.
    assert build_artwork_svg(JAZZ) == build_artwork_svg(JAZZ.model_copy(deep=True))


def test_artwork_does_not_depend_on_fields_outside_the_seed() -> None:
    # Only title and category feed the seed, so re-rendering after a price or venue edit must not
    # reshuffle the poster the host has already seen.
    edited = JAZZ.model_copy(update={"price": "£20", "venue": "Somewhere else"})
    assert build_artwork_svg(edited) == build_artwork_svg(JAZZ)


def test_a_missing_category_is_still_deterministic() -> None:
    plain = EventIn(title="Tea", description="Cake too.")
    assert build_artwork_svg(plain) == build_artwork_svg(plain)
    assert build_theme_css(plain) == build_theme_css(plain)


def test_the_seed_survives_a_separate_interpreter(tmp_path: Path) -> None:
    """The assertion the whole module hangs on: a builtin ``hash()`` seed is salted per process, so
    it passes every same-process test above and still gives a different poster on every run. Only
    a second interpreter — with a different ``PYTHONHASHSEED`` — catches it."""
    import os
    import subprocess
    import sys

    script = (
        "from promokit.generators.artwork import build_artwork_svg\n"
        "from promokit.schemas import EventIn\n"
        "print(build_artwork_svg(EventIn(title='Jazz Night at the Old Mill', "
        "description='x', category='Music')))\n"
    )
    env = {**os.environ, "PYTHONHASHSEED": "1"}
    first = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True, env=env
    )
    env["PYTHONHASHSEED"] = "2"
    second = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True, env=env
    )

    assert first.stdout == second.stdout
    assert first.stdout.strip() == build_artwork_svg(
        EventIn(title="Jazz Night at the Old Mill", description="x", category="Music")
    )


# --- Distinctness — the reason the change exists ----------------------------------------------


def test_different_titles_yield_different_artwork() -> None:
    one = EventIn(title="Quiz Night", description="Six rounds.")
    other = EventIn(title="Poetry Open Mic", description="Six rounds.")
    assert build_artwork_svg(one) != build_artwork_svg(other)


def test_every_golden_event_gets_its_own_artwork() -> None:
    # Before this change the hero was one fixed gradient for all eighteen.
    svgs = {
        record["id"]: build_artwork_svg(EventIn(**record["event"])) for record in _golden_events()
    }
    assert len(set(svgs.values())) == len(svgs)


# --- Palette selection ------------------------------------------------------------------------


def test_one_category_gives_one_palette_regardless_of_title() -> None:
    first = EventIn(title="Jazz Night", description="x", category="Music")
    second = EventIn(title="Brass Band in the Park", description="y", category="Music")
    assert palette_for(first) == palette_for(second)
    assert build_theme_css(first) == build_theme_css(second)


def test_category_matching_ignores_case_and_padding() -> None:
    assert palette_for(EventIn(title="a", description="x", category="  MUSIC ")) == palette_for(
        EventIn(title="b", description="x", category="music")
    )


def test_different_categories_generally_get_different_palettes() -> None:
    # Eight palettes and more categories than that, so collisions are expected — "generally", not
    # "always". The golden set's categories must still spread across most of the table.
    categories = {
        record["event"]["category"]
        for record in _golden_events()
        if record["event"].get("category")
    }
    palettes = {
        palette_for(EventIn(title="t", description="d", category=category))
        for category in categories
    }
    assert len(palettes) >= len(PALETTES) // 2


def test_theme_css_overrides_every_template_variable() -> None:
    css = build_theme_css(JAZZ)
    palette = palette_for(JAZZ)
    assert css.startswith(":root {")
    for variable, colour in (
        ("--poster-bg", palette.bg),
        ("--poster-fg", palette.fg),
        ("--poster-muted", palette.muted),
        ("--poster-accent", palette.accent),
    ):
        assert f"{variable}: {colour};" in css


# --- No input leakage (D2/EV-8) ---------------------------------------------------------------


def test_no_event_text_reaches_the_artwork_markup() -> None:
    event = EventIn(
        title='Gilbert & Sullivan: "The Mikado" <script>',
        description="Comic opera & chorus",
        category="Theatre",
        venue="Riverside Hall",
        price="£15",
    )
    svg = build_artwork_svg(event)
    for text in (event.title, event.description, event.venue, event.price, event.category):
        assert text is not None
        assert text not in svg
    # Nothing markup-significant survived, so there is nothing for the caller to escape.
    assert "<script" not in svg
    assert svg.startswith("<svg ") and svg.endswith("</svg>")


def test_every_golden_artwork_is_built_only_from_numbers_and_hex_colours() -> None:
    """The structural version of the leakage check: whatever the event contains, the markup is
    made of the module's own vocabulary — tag names, numeric attributes, and ``#rrggbb`` fills."""
    allowed = re.compile(r'[A-Za-z0-9 ."#=<>/:,._\-()]*')
    for record in _golden_events():
        svg = build_artwork_svg(EventIn(**record["event"]))
        assert allowed.fullmatch(svg), record["id"]
        for token in svg.split('fill="')[1:]:
            colour = token.split('"')[0]
            assert re.fullmatch(r"#[0-9a-f]{6}", colour), f"{record['id']}: {colour}"


# --- Contrast — the check that stops an illegible palette shipping ----------------------------


def _channel_luminance(value: int) -> float:
    channel = value / 255
    return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4


def _relative_luminance(colour: str) -> float:
    hexed = colour.lstrip("#")
    red, green, blue = (_channel_luminance(int(hexed[i : i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast_ratio(one: str, other: str) -> float:
    darker, lighter = sorted((_relative_luminance(one), _relative_luminance(other)))
    return (lighter + 0.05) / (darker + 0.05)


@pytest.mark.parametrize("palette", PALETTES, ids=lambda p: p.accent)
def test_every_palette_is_legible(palette: Palette) -> None:
    # The title and date sit on `bg`, so both clear WCAG AA for body text (4.5:1); the kicker is
    # 30px, which AA counts as large text (3:1). A mistyped hex digit fails here rather than
    # shipping a poster nobody can read — no other test would catch it.
    assert _contrast_ratio(palette.fg, palette.bg) >= 4.5
    assert _contrast_ratio(palette.muted, palette.bg) >= 4.5
    assert _contrast_ratio(palette.accent, palette.bg) >= 3.0
