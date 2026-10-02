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
