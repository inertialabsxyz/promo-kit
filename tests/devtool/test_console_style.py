"""The look of the console: the admin design "Harbour" of the efimera-ticket repository.

The tokens are a file that is copied from a different repository. ``test_harbour_files.py`` holds
the copy to a recorded checksum. The tests here hold what makes the copy useful. The values are
the ones of the guidelines, the dark theme gives each colour a new value, no page uses a colour of
its own, and each pair of colours that the console uses has sufficient contrast.

The rules are in ``planning/admin-design-guidelines.md`` of efimera-ticket ("Colour",
"Typography", "The token file").
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parents[2] / "devtool" / "static"
HARBOUR_DIR = STATIC_DIR / "harbour"
TOKENS_PATH = HARBOUR_DIR / "tokens.css"
FONT_PATH = HARBOUR_DIR / "fonts" / "inter-latin-wght-normal.woff2"

STYLES = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
TOKENS = TOKENS_PATH.read_text(encoding="utf-8")
PAGES = ("compare.html", "index.html", "login.html")

# The commit of efimera-ticket that the copies came from. `test_harbour_files.py` holds the
# checksums of the copies and says how to take a new version.
SOURCE_COMMIT = "2915302363733eee314ead0dcbea0ed0e5a502a3"

# The guidelines, "Colour" -> "Tokens" and "Status colours". The checksum already holds these
# values. They are written here also, so that a person can read what the console uses, and so
# that a new copy with different values is a decision and not an accident.
LIGHT = {
    "--bg": "#f3f6f5",
    "--surface": "#ffffff",
    "--surface-2": "#e8eeec",
    "--text": "#14231f",
    "--soft": "#4d5f5a",
    "--line": "#d3dcd9",
    "--accent": "#0f766e",
    "--on-accent": "#ffffff",
    "--accent-text": "#0b5f59",
    "--tint": "#dff3f0",
    "--ok": "#1a6b34",
    "--ok-bg": "#e2f3e6",
    "--warn": "#8a5200",
    "--warn-bg": "#fdf0d5",
    "--bad": "#b3261e",
    "--bad-bg": "#fde7e5",
    "--info": "#1d5fa8",
    "--info-bg": "#e3effb",
}
DARK = {
    "--bg": "#0d1514",
    "--surface": "#142120",
    "--surface-2": "#1b2b29",
    "--text": "#e4eeec",
    "--soft": "#9db0ac",
    "--line": "#2a3b39",
    "--accent": "#4fd1c5",
    "--on-accent": "#06201d",
    "--accent-text": "#6fdcd2",
    "--tint": "#143835",
    "--ok": "#8fd9a4",
    "--ok-bg": "#15301d",
    "--warn": "#f2c466",
    "--warn-bg": "#3a2a08",
    "--bad": "#ff9d95",
    "--bad-bg": "#3d1614",
    "--info": "#94c4f5",
    "--info-bg": "#12283f",
}
# The same in the two themes: sizes and fonts.
FIXED = {"--radius": "12px", "--control": "44px", "--fs": "16px"}

_DECLARATION = re.compile(r"(--[a-z0-9-]+)\s*:\s*([^;]+);")
_HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
_COLOUR = re.compile(r"#[0-9a-f]{6}")


def _theme_blocks() -> tuple[str, str]:
    """The light ``.admin-theme`` block of the token file and the dark one, in that order."""
    blocks = re.findall(r"\.admin-theme\s*\{([^}]*)\}", TOKENS)
    assert len(blocks) == 2, "expected one light and one dark .admin-theme block"
    assert "@media (prefers-color-scheme: dark)" in TOKENS
    return blocks[0], blocks[1]


def _tokens(block: str) -> dict[str, str]:
    return {name: " ".join(value.split()) for name, value in _DECLARATION.findall(block)}


def _themes() -> list[tuple[str, dict[str, str]]]:
    light = _tokens(_theme_blocks()[0])
    return [("light", light), ("dark", {**light, **_tokens(_theme_blocks()[1])})]


def _rules() -> str:
    """The stylesheet of the console with its comments removed."""
    return re.sub(r"/\*.*?\*/", "", STYLES, flags=re.S)


def test_the_source_commit_is_recorded_in_the_stylesheet_and_in_the_docs() -> None:
    harbour_files = Path(__file__).with_name("test_harbour_files.py").read_text(encoding="utf-8")
    docs = Path(__file__).resolve().parents[2] / "docs" / "deployment.md"
    assert f'SOURCE_COMMIT = "{SOURCE_COMMIT}"' in harbour_files
    assert SOURCE_COMMIT in STYLES
    assert SOURCE_COMMIT in docs.read_text(encoding="utf-8")


def test_the_light_tokens_are_harbours() -> None:
    light = _tokens(_theme_blocks()[0])
    for name, value in {**LIGHT, **FIXED}.items():
        assert light.get(name) == value, name


def test_dark_mode_redefines_every_theme_relative_token() -> None:
    light = _tokens(_theme_blocks()[0])
    dark = _tokens(_theme_blocks()[1])
    for name, value in DARK.items():
        assert dark.get(name) == value, name
    # Each token that is a colour in the light theme has a value in the dark theme.
    colours = {name for name, value in light.items() if _COLOUR.fullmatch(value)}
    assert colours <= set(dark), colours - set(dark)
    assert "color-scheme: dark" in _theme_blocks()[1]


def test_the_fixed_tokens_stay_fixed_in_dark_mode() -> None:
    # Sizes and fonts are the same in the two themes: only the colours change.
    dark = _tokens(_theme_blocks()[1])
    for name in (*FIXED, "--sans", "--mono"):
        assert name not in dark, name


def test_the_console_defines_no_token_of_its_own_and_keeps_no_brand_token() -> None:
    # "Do not write a second set of values." The stylesheet of the console only uses the tokens.
    # The two custom properties that it sets are the tone of a message, and each takes a token.
    own = {name: value.strip() for name, value in _DECLARATION.findall(_rules())}
    assert set(own) == {"--tone", "--tone-bg"}
    token_names = set(_tokens(_theme_blocks()[0]))
    for name in set(re.findall(r"var\((--[a-z0-9-]+)", _rules())):
        assert name in token_names | set(own), name
    # The brand of the venue (the paper background, the vermilion, the serif) is gone.
    for static in (STYLES, *(STATIC_DIR.joinpath(page).read_text("utf-8") for page in PAGES)):
        for brand in ("--paper", "--ink", "--gold", "Fraunces", "Archivo", "DM Mono"):
            assert brand not in static, brand


def test_no_rule_hardcodes_a_colour() -> None:
    # A colour is always a `var()`. A literal one does not follow the theme. The one exception is
    # the keyword `white` below a generated web page or email, which must not follow the theme.
    rules = _rules()
    assert _HEX.findall(rules) == []
    assert "rgb(" not in rules
    assert "hsl(" not in rules
    named = re.findall(r"(?m)^\s*(?:background|color|border[a-z-]*):\s*(white|black)\b", rules)
    assert named == ["white"]
    assert re.search(r"\.rendered-html \{[^}]*background: white;", rules)


def test_no_page_hardcodes_a_colour() -> None:
    for name in PAGES:
        page = STATIC_DIR.joinpath(name).read_text(encoding="utf-8")
        for style in re.findall(r"<style>(.*?)</style>", page, re.S):
            assert _HEX.findall(style) == [], name
            assert "rgb(" not in style, name
        assert "style=" not in page, name


def test_inter_is_hosted_by_the_console_and_named_first() -> None:
    # One family for all text, from a file of the console. No request to a font service.
    face = re.search(r"@font-face \{([^}]*)\}", STYLES)
    assert face is not None
    assert "font-family: Inter;" in face.group(1)
    assert "font-weight: 100 900;" in face.group(1)
    assert 'url("harbour/fonts/inter-latin-wght-normal.woff2")' in face.group(1)
    assert FONT_PATH.is_file()

    tokens = _tokens(_theme_blocks()[0])
    assert tokens["--sans"].startswith("Inter,")
    assert tokens["--mono"].startswith("ui-monospace")
    for static in (STYLES, *(STATIC_DIR.joinpath(page).read_text("utf-8") for page in PAGES)):
        assert "http://" not in static
        assert "https://" not in static
        assert "@import" not in static


def test_every_page_uses_the_tokens_then_the_shared_stylesheet() -> None:
    pages = sorted(STATIC_DIR.glob("*.html"))
    assert {page.name for page in pages} == set(PAGES)
    for page in pages:
        text = page.read_text(encoding="utf-8")
        tokens = text.find('href="/static/harbour/tokens.css"')
        styles = text.find('href="/static/styles.css"')
        assert 0 < tokens < styles, page.name
        # In a console that has only admin pages, the element with the tokens is <html>.
        assert '<html lang="en" class="admin-theme">' in text, page.name
        assert '<span class="brand-name">Promo-kit</span>' in text, page.name


def test_there_is_no_theme_switch_and_nothing_is_stored() -> None:
    # The theme follows the device. No script reads or keeps a choice.
    for path in sorted(STATIC_DIR.glob("*.js")):
        script = path.read_text(encoding="utf-8")
        for word in ("localStorage", "sessionStorage", "prefers-color-scheme", "data-theme"):
            assert word not in script, (path.name, word)
    assert "prefers-color-scheme" not in _rules()


def _luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    """WCAG 2.x contrast ratio between two ``#rrggbb`` colours."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _declarations(selector: str) -> dict[str, str]:
    """The declarations of the one rule in the stylesheet with exactly this selector."""
    bodies = re.findall(rf"(?m)^{re.escape(selector)} \{{([^}}]*)\}}", _rules())
    assert len(bodies) == 1, selector
    return {
        name: value.strip() for name, value in re.findall(r"([a-z-]+)\s*:\s*([^;]+);", bodies[0])
    }


def test_text_meets_wcag_aa_on_the_surface_it_sits_on() -> None:
    # 4.5:1 for each pair of text and background that the console uses, in the two themes.
    for theme, t in _themes():
        pairs = [
            # Body text, secondary text and links, on the page, a card and an inset area.
            *[
                (text, surface)
                for text in ("--text", "--soft", "--accent-text")
                for surface in ("--bg", "--surface", "--surface-2")
            ],
            ("--on-accent", "--accent"),  # the primary button, the logo
            ("--accent-text", "--tint"),  # the current row of a list, a quiet button on hover
            # The navigation bar.
            ("--nav-text", "--nav-bg"),
            ("--nav-soft", "--nav-bg"),
            ("--nav-on-text", "--nav-on-bg"),
            ("--nav-text", "--nav-on-bg"),
            # A status label and the title of a message use the text colour on its background.
            ("--ok", "--ok-bg"),
            ("--warn", "--warn-bg"),
            ("--bad", "--bad-bg"),
            ("--info", "--info-bg"),
            # The body of a message is primary text on the status background.
            ("--text", "--bad-bg"),
            ("--text", "--warn-bg"),
            ("--text", "--info-bg"),
            # The mark "Ready" on a tab, selected or not, and an error next to a field.
            ("--ok", "--surface"),
            ("--ok", "--surface-2"),
            ("--bad", "--surface"),
        ]
        for text, surface in pairs:
            assert _contrast(t[text], t[surface]) >= 4.5, (theme, text, surface)


def test_control_borders_and_the_focus_ring_have_3_to_1() -> None:
    for theme, t in _themes():
        for colour, surface in [
            ("--soft", "--surface"),  # the border of a field and of a secondary button
            ("--soft", "--bg"),
            ("--accent", "--bg"),  # the focus ring, on each surface where a control is
            ("--accent", "--surface"),
            ("--accent", "--surface-2"),
            ("--accent", "--nav-bg"),
        ]:
            assert _contrast(t[colour], t[surface]) >= 3, (theme, colour, surface)


def test_a_control_has_a_soft_border_and_is_44_px_high() -> None:
    # `--line` has less than 3:1 on a surface. It is for dividers and cards, never for the border
    # of a control (guidelines, "Tokens"). This is different from the mockups.
    field = _declarations('input[type="text"],\ninput[type="password"],\ntextarea,\nselect')
    button = _declarations(".btn")
    for rule in (field, button):
        assert rule["border"] == "1px solid var(--soft)"
        assert rule["min-height"] == "var(--control)"
    for theme, t in _themes():
        assert _contrast(t["--line"], t["--surface"]) < 3, theme


def test_the_focus_ring_is_3_px_in_the_accent_colour() -> None:
    assert _declarations(":focus-visible")["outline"] == "3px solid var(--accent)"
    assert "outline: none" not in _rules()
    assert "outline: 0" not in _rules()


def test_a_status_label_uses_the_text_colour_on_its_own_background() -> None:
    # The over-limit count and the "Failed" tab are the danger label: `--bad` on `--bad-bg`.
    for tone in ("ok", "warn", "bad", "info"):
        rule = _declarations(f".pill.{tone}")
        assert rule["color"] == f"var(--{tone})", tone
        assert rule["background"] == f"var(--{tone}-bg)", tone
    app = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert 'status.className = "status pill bad"' in app
    assert 'node.classList.add(over ? "bad" : "ok")' in app


def test_the_accent_fill_is_never_a_text_colour() -> None:
    # Links and the selected item use `--accent-text`. `--accent` is a fill and the focus ring.
    assert not re.search(r"(?m)^\s*color:\s*var\(--accent\)", _rules())


def test_no_text_is_smaller_than_13_px() -> None:
    # Body text is 16 px. Sizes are in rem, so that a size in a size does not get smaller.
    for size, unit in re.findall(r"font-size:\s*([0-9.]+)(rem|em|px)", _rules()):
        pixels = float(size) * (1 if unit == "px" else 16)
        assert unit != "em", "use rem: an em size gets smaller in a nested element"
        assert pixels >= 13, f"{size}{unit}"


def test_motion_stops_when_the_device_asks_for_reduced_motion() -> None:
    reduced = re.search(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\n\}", _rules(), re.S)
    assert reduced is not None
    assert "animation: none !important" in reduced.group(1)
