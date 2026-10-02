"""The console's look — Efímera's design system, as efimera-ticket defines it.

The tokens are lifted from another repository, so nothing here can check them against their
source. What can be held is what makes the lift worth anything: the values are the documented
ones, dark mode redefines every theme-relative token, and no page reaches past the tokens for a
colour of its own — which is the design system's own rule, and the only thing that keeps the two
products looking like one.
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parents[2] / "devtool" / "static"
STYLES = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")

# efimera-ticket `planning/design-system.md`, "Color tokens" and "Dark mode".
LIGHT = {
    "--paper": "#f3efe6",
    "--paper-2": "#ece6d8",
    "--ink": "#1c1813",
    "--ink-soft": "#544c40",
    "--accent": "#df4626",
    "--accent-deep": "#b8331a",
    "--line": "#cbc1ac",
    "--gold": "#b08537",
    "--radius": "3px",
    "--paper-fixed": "#f3efe6",
    "--ink-fixed": "#1c1813",
    "--line-fixed": "#cbc1ac",
    "--accent-shadow": "#b8331a",
    "--ticket-from": "#fffdf8",
    "--ticket-to": "#f6f1e6",
}
DARK = {
    "--paper": "#14110d",
    "--paper-2": "#1f1a15",
    "--ink": "#ece6d8",
    "--ink-soft": "#b3a995",
    "--accent": "#df4626",
    "--accent-deep": "#ef6b4a",
    "--line": "#3a3329",
    "--gold": "#c79a4a",
    "--ticket-from": "#262019",
    "--ticket-to": "#1c1712",
}

_DECLARATION = re.compile(r"(--[a-z0-9-]+)\s*:\s*([^;]+);")
_HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def _root_blocks() -> tuple[str, str]:
    """The light ``:root`` block and the dark one, in that order."""
    blocks = re.findall(r":root\s*\{([^}]*)\}", STYLES)
    assert len(blocks) == 2, "expected one light and one dark :root block"
    assert "prefers-color-scheme: dark" in STYLES
    return blocks[0], blocks[1]


def _tokens(block: str) -> dict[str, str]:
    return {name: value.strip() for name, value in _DECLARATION.findall(block)}


def test_the_light_tokens_are_efimeras() -> None:
    light = _tokens(_root_blocks()[0])
    for name, value in LIGHT.items():
        assert light.get(name) == value, name


def test_dark_mode_redefines_every_theme_relative_token() -> None:
    dark = _tokens(_root_blocks()[1])
    for name, value in DARK.items():
        assert dark.get(name) == value, name


def test_the_fixed_tokens_stay_fixed_in_dark_mode() -> None:
    # The header band, text on an accent fill and a rendered email look the same in both themes.
    dark = _tokens(_root_blocks()[1])
    for name in (
        "--paper-fixed",
        "--ink-fixed",
        "--line-fixed",
        "--accent-shadow",
        "--sheet-fixed",
    ):
        assert name not in dark, name


def test_no_rule_hardcodes_a_colour() -> None:
    # Outside the two token blocks, a colour is always a `var()`. A literal one would not follow
    # dark mode, and would not follow efimera-ticket if its palette moved.
    rules = STYLES
    for block in _root_blocks():
        rules = rules.replace(block, "")
    assert _HEX.findall(rules) == []
    assert "rgb(" not in rules
    assert "hsl(" not in rules


def test_no_page_hardcodes_a_colour() -> None:
    for page in sorted(STATIC_DIR.glob("*.html")):
        for style in re.findall(r"<style>(.*?)</style>", page.read_text(encoding="utf-8"), re.S):
            assert _HEX.findall(style) == [], page.name
            assert "rgb(" not in style, page.name


def test_the_three_brand_fonts_are_loaded_and_named() -> None:
    for family in ("Fraunces", "Archivo", "DM+Mono"):
        assert family in STYLES.split(":root")[0], family
    tokens = _tokens(_root_blocks()[0])
    assert tokens["--serif"].startswith('"Fraunces"')
    assert tokens["--sans"].startswith('"Archivo"')
    assert tokens["--mono"].startswith('"DM Mono"')


def test_every_page_uses_the_shared_stylesheet() -> None:
    pages = sorted(STATIC_DIR.glob("*.html"))
    assert {page.name for page in pages} == {"compare.html", "index.html", "login.html"}
    for page in pages:
        assert 'href="/static/styles.css"' in page.read_text(encoding="utf-8"), page.name


def _luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    """WCAG 2.x contrast ratio between two ``#rrggbb`` colours."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _over(tint: str, surface: str) -> str:
    """A translucent ``rgb(r g b / a%)`` tint composited onto an opaque surface."""
    match = re.fullmatch(r"rgb\((\d+) (\d+) (\d+) / (\d+)%\)", tint)
    assert match, tint
    *fill, alpha = (int(part) for part in match.groups())
    under = [int(surface[i : i + 2], 16) for i in (1, 3, 5)]
    mixed = [
        round(f * alpha / 100 + u * (1 - alpha / 100)) for f, u in zip(fill, under, strict=True)
    ]
    return "#" + "".join(f"{channel:02x}" for channel in mixed)


def _declarations(selector: str) -> dict[str, str]:
    """The declarations of the one rule in the stylesheet with exactly this selector."""
    bodies = re.findall(rf"(?m)^{re.escape(selector)} \{{([^}}]*)\}}", STYLES)
    assert len(bodies) == 1, selector
    return {
        name: value.strip() for name, value in re.findall(r"([a-z-]+)\s*:\s*([^;]+);", bodies[0])
    }


def test_small_text_meets_wcag_aa_on_the_surface_it_sits_on() -> None:
    # efimera-ticket pins AA for its own tokens; the console adds pairings it never uses (the ok
    # pill, tinted alerts, small text on a fill), so they are held here in both themes.
    light = _tokens(_root_blocks()[0])
    for theme, t in (("light", light), ("dark", {**light, **_tokens(_root_blocks()[1])})):
        tinted = _over(t["--accent-tint"], t["--paper"])
        pairs = [
            ("--ok", t["--ok-tint"]),
            ("--accent-deep", tinted),
            ("--ink", tinted),
            ("--ink-soft", tinted),
            ("--paper-fixed", t["--accent-shadow"]),
            ("--line-fixed", t["--ink-fixed"]),
        ]
        for surface in ("--paper", "--paper-2", "--ticket-from", "--ticket-to"):
            pairs += [(text, t[surface]) for text in ("--ink", "--ink-soft", "--accent-deep")]
        for text, surface in pairs:
            assert _contrast(t[text], surface) >= 4.5, (theme, text, surface)


def test_small_text_on_a_fill_uses_the_deep_accent() -> None:
    # Paper on the plain accent is 3.6:1 — enough for the button's label, not for a 10px pill.
    for selector in ('.status[data-status="error"]', ".count.over"):
        rule = _declarations(selector)
        assert rule["color"] == "var(--paper-fixed)", selector
        assert rule["background"] == "var(--accent-shadow)", selector


def test_gold_is_never_a_text_colour() -> None:
    # 3.3:1 on a light card. It may fill a bar or rule a line, not set type.
    assert not re.search(r"(?m)^\s*color:\s*var\(--gold\)", STYLES)
