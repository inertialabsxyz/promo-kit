"""Procedural hero artwork for the poster (FR-3, §12 determinism).

The poster's hero is the host's ``imageUrl`` when it supplies one and the image loads. When it
doesn't — no URL, a URL the address policy refuses, or an image that misses the bounded wait — the
hero falls back to artwork generated *from the event itself* rather than to one fixed gradient
every event shares.

Everything here is pure: no browser, no LLM, no network, no I/O. The SVG is built from hashed
integers, a hand-curated palette table, and a seeded ``random.Random`` — so the same event yields
byte-identical artwork in every process (§12), and no event-derived string ever reaches the markup
(D2/EV-8: nothing to escape and nothing to invent).
"""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Callable
from dataclasses import dataclass

from promokit.schemas import EventIn

# The hero's own coordinate space. `preserveAspectRatio="xMidYMid slice"` scales it like the
# `object-fit: cover` the host image gets, so the artwork fills the hero whatever
# `--poster-panel-height` the template sets.
ARTWORK_WIDTH = 1080
ARTWORK_HEIGHT = 880


@dataclass(frozen=True)
class Palette:
    """The four colours a poster theme is made of, matching the template's CSS variables."""

    bg: str
    fg: str
    muted: str
    accent: str


# Hand-curated, not computed: contrast is judged by eye once, here, rather than gambled on at
# render time. `fg` and `muted` clear WCAG AA on `bg` and `accent` clears AA for large text —
# asserted in tests/unit/test_artwork.py, which is the only thing standing between a mistyped hex
# digit and an illegible poster.
PALETTES: tuple[Palette, ...] = (
    Palette(bg="#1a1014", fg="#fff6f0", muted="#d9c3ba", accent="#f2683c"),  # ember
    Palette(bg="#0b1a24", fg="#f2fbff", muted="#b6d3e0", accent="#3fc1c9"),  # ocean
    Palette(bg="#0e1a12", fg="#f3fbf3", muted="#bcd6c2", accent="#6fcf6a"),  # forest
    Palette(bg="#17101f", fg="#f9f2ff", muted="#cfc0dd", accent="#b57bff"),  # plum
    Palette(bg="#101426", fg="#f2f4ff", muted="#c0c6e0", accent="#7b8cff"),  # dusk
    Palette(bg="#1c1710", fg="#fdf7ec", muted="#ddcfb4", accent="#e8b64c"),  # sand
    Palette(bg="#1d1016", fg="#fff2f6", muted="#e0c2ce", accent="#ff6f91"),  # rose
    Palette(bg="#12161a", fg="#f4f7fa", muted="#c3ccd6", accent="#62b6ff"),  # slate
)

_WHITESPACE = re.compile(r"\s+")


def _normalise(text: str) -> str:
    return _WHITESPACE.sub(" ", text.strip().lower())


def _digest(text: str) -> int:
    """A stable 64-bit integer for ``text``.

    **``hashlib``, never the builtin ``hash()``.** CPython salts ``hash()`` per process via
    ``PYTHONHASHSEED``, so a builtin-hash seed gives the same event a different poster on every
    run — §12 determinism silently broken, while every single-process test (including the EV-5
    distinctness one) still passes. This is the single most likely bug in this module.
    """
    return int.from_bytes(hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest(), "big")


def artwork_seed(event: EventIn) -> int:
    """The event's visual identity: its normalised title, plus its category when it has one."""
    key = _normalise(event.title)
    if event.category:
        key = f"{_normalise(event.category)}|{key}"
    return _digest(key)


def palette_for(event: EventIn) -> Palette:
    """Pick the palette by category when there is one — so every "Music" event shares a look —
    and by the title seed otherwise, so an uncategorised event still gets a stable palette."""
    key = _digest(_normalise(event.category)) if event.category else artwork_seed(event)
    return PALETTES[key % len(PALETTES)]


def _rgb(colour: str) -> tuple[int, int, int]:
    value = colour.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _mix(start: str, end: str, position: float) -> str:
    """The colour ``position`` of the way from ``start`` to ``end``."""
    channels = (round(a + (b - a) * position) for a, b in zip(_rgb(start), _rgb(end), strict=True))
    return "#" + "".join(f"{channel:02x}" for channel in channels)


_RAMP_STEPS = 5


def _ramp(palette: Palette) -> list[str]:
    """Shades from the accent towards the background — the shapes stay tonally in the palette's
    family, so the hero and the panel below it read as one poster."""
    return [_mix(palette.accent, palette.bg, step / _RAMP_STEPS) for step in range(_RAMP_STEPS)]


# --- Pattern families -------------------------------------------------------------------------
# Each returns SVG elements built only from numbers and colours off the ramp. A handful of large
# shapes, deliberately: the hero sits behind nothing at 1080x880, so a few big forms read as
# composition where many small ones read as noise.


def _arcs(rng: random.Random, ramp: list[str]) -> list[str]:
    """Concentric rings swelling out of one corner."""
    centre_x = rng.choice((0, ARTWORK_WIDTH))
    centre_y = rng.choice((0, ARTWORK_HEIGHT))
    radius = rng.randint(1000, 1400)
    shapes = []
    for index in range(rng.randint(4, 6)):
        shapes.append(
            f'<circle cx="{centre_x}" cy="{centre_y}" r="{radius}" '
            f'fill="{ramp[index % len(ramp)]}"/>'
        )
        radius = int(radius * rng.uniform(0.62, 0.78))
    return shapes


def _bands(rng: random.Random, ramp: list[str]) -> list[str]:
    """Broad diagonal stripes of uneven weight."""
    angle = rng.choice((-30, -15, 15, 30))
    pivot_x, pivot_y = ARTWORK_WIDTH // 2, ARTWORK_HEIGHT // 2
    shapes = []
    offset = -500
    while offset < ARTWORK_HEIGHT + 400:
        height = rng.randint(90, 240)
        shapes.append(
            f'<rect x="-500" y="{offset}" width="2100" height="{height}" '
            f'fill="{rng.choice(ramp)}" transform="rotate({angle} {pivot_x} {pivot_y})"/>'
        )
        offset += height + rng.randint(20, 100)
    return shapes


def _blobs(rng: random.Random, ramp: list[str]) -> list[str]:
    """A few oversized overlapping ellipses."""
    shapes = []
    for index in range(rng.randint(3, 5)):
        shapes.append(
            f'<ellipse cx="{rng.randint(0, ARTWORK_WIDTH)}" cy="{rng.randint(0, ARTWORK_HEIGHT)}" '
            f'rx="{rng.randint(260, 560)}" ry="{rng.randint(240, 520)}" '
            f'fill="{ramp[index % len(ramp)]}"/>'
        )
    return shapes


def _peaks(rng: random.Random, ramp: list[str]) -> list[str]:
    """A ridge line rising off the bottom edge."""
    columns = 4
    step = ARTWORK_WIDTH // columns
    heights = [rng.randint(120, 620) for _ in range(columns + 1)]
    shapes = []
    for index in range(columns):
        left, right = index * step, (index + 1) * step
        shapes.append(
            f'<polygon points="{left},{ARTWORK_HEIGHT} {left},{heights[index]} '
            f'{right},{heights[index + 1]} {right},{ARTWORK_HEIGHT}" '
            f'fill="{ramp[index % len(ramp)]}"/>'
        )
    return shapes


_FAMILIES: tuple[Callable[[random.Random, list[str]], list[str]], ...] = (
    _arcs,
    _bands,
    _blobs,
    _peaks,
)


def _grain(rng: random.Random) -> str:
    """A low-opacity noise wash. ``feTurbulence`` is seeded and spec-defined, so it renders the
    same pixels every time — the only randomness is which seed the event gets."""
    seed = rng.randint(0, 999)
    return (
        f'<filter id="poster-grain"><feTurbulence type="fractalNoise" baseFrequency="0.9" '
        f'numOctaves="2" seed="{seed}"/></filter>'
        f'<rect width="{ARTWORK_WIDTH}" height="{ARTWORK_HEIGHT}" '
        f'filter="url(#poster-grain)" opacity="0.09"/>'
    )


def build_artwork_svg(event: EventIn) -> str:
    """Inline SVG hero artwork derived from the event. Pure and browser-free, like
    ``build_poster_html``.

    The randomness is seeded explicitly from the event (§12: if the system uses randomness, seed
    it), so this is a deterministic function of the event's title and category. The markup holds
    only numbers and hex colours from the tables above — no event text reaches it, so there is
    nothing to escape and no path for input to leak into the artwork.
    """
    rng = random.Random(artwork_seed(event))
    palette = palette_for(event)
    ramp = _ramp(palette)
    family = rng.choice(_FAMILIES)

    parts = [
        f'<rect width="{ARTWORK_WIDTH}" height="{ARTWORK_HEIGHT}" fill="{palette.bg}"/>',
        *family(rng, ramp),
    ]
    if rng.random() < 0.5:
        parts.append(_grain(rng))

    return (
        f'<svg class="poster__artwork" viewBox="0 0 {ARTWORK_WIDTH} {ARTWORK_HEIGHT}" '
        'preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg" '
        'aria-hidden="true">' + "".join(parts) + "</svg>"
    )


def build_theme_css(event: EventIn) -> str:
    """The ``:root`` override that points the template's CSS variables at the event's palette.

    Without it the template's fixed amber accent clashes with a generated hero; with it, FR-3's
    "per-template styling is exposed as CSS variables" finally has a code path that uses it.
    """
    palette = palette_for(event)
    return (
        ":root {"
        f" --poster-bg: {palette.bg};"
        f" --poster-fg: {palette.fg};"
        f" --poster-muted: {palette.muted};"
        f" --poster-accent: {palette.accent};"
        " }"
    )
