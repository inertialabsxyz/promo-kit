# Step 1 — Phase 1: Procedural poster artwork

**Branch:** `feat/poster-artwork`
**Depends on:** current `main`
**Runs in parallel with:** nothing

**Prompt:**

You are adding **generated hero artwork** to promo-kit's poster generator. Read **requirements
FR-3** (poster: template + event image, 1080×1350, per-template styling exposed as CSS variables),
**FR-9** (fail-soft partial results), **EV-5** (renders at declared dimensions, non-empty, no
clipping/overflow), **EV-8/D2** (no invented facts), and **§12** (determinism — same input, same
output, seeded randomness) in `docs/promo-kit-requirements.md`. Also read **architecture §7**
("Poster").

Your scope is the poster's *visual fallback*. One new module, one template, one generator function,
and their tests.

### The problem

When the host supplies `event.imageUrl` the poster renders it as an `<img>` over the hero. When it
doesn't — or the URL fails the address policy, or the image doesn't load inside the bounded wait —
the poster falls back to a **single fixed CSS gradient** on `.poster__hero`
(`templates/poster/default.html:54`):

```css
background: linear-gradient(135deg, var(--poster-accent), var(--poster-bg));
```

That gradient is byte-identical for every event. Nothing derives colour, pattern, or composition
from the event's own details. **17 of the 18 golden events carry no `imageUrl`**, and the one that
does (`jazz-night-full`) points at a non-resolving host — so EV-5 renders the same bare gradient
eighteen times, and any host that doesn't supply artwork gets visually identical posters for every
event it promotes.

Replace that gradient with artwork **generated from the event itself**.

### Context (what you can rely on)

- `src/promokit/generators/poster.py` — yours, but you are changing **one function**.
  `build_poster_html` (line 118) is pure, browser-free, HTML-escapes every interpolated value, and
  is already unit-testable. It fills four placeholders by plain `str.replace`: `{{IMAGE_BLOCK}}`,
  `{{KICKER}}`, `{{TITLE}}`, `{{DATE_BLOCK}}`. **This is the only function in the file you need to
  touch.**
- `render_poster` (line 303) vets `event.imageUrl` against the address policy and, on rejection,
  `model_copy(update={"imageUrl": None})` — then calls `build_poster_html`. Leave it alone.
- `_render_page` / `_request_guard` / `_settle_image` (lines 202–268) handle the untrusted image:
  route interception, redirect re-checking, a `poster_image_max_bytes` body cap, and a bounded wait
  that runs `_DROP_IMAGE_JS` (`document.querySelector('.poster__img').remove()`) on timeout. **Leave
  all of it alone** — see the layering note in your task, which is what lets you avoid touching it.
- `_MEASURE_JS` (line 148) auto-shrinks `.poster__title` until it fits and reports the layout metrics
  EV-5 asserts on. Untouched.
- `templates/poster/default.html` — yours. `:root` declares `--poster-bg`, `--poster-fg`,
  `--poster-muted`, `--poster-accent`, `--poster-panel-height` (470px), `--poster-pad`,
  `--poster-font`, `--poster-title-size`. The hero is `flex: 1 1 auto` (so 880px tall at the default
  panel height); `.poster__img` is `position: absolute; inset: 0; object-fit: cover`.
- `src/promokit/config.py` (**frozen**) — read only. This phase adds **no** setting: the artwork is
  the base rendering path, always on, not an optional step to gate.
- `src/promokit/schemas.py` (**frozen**) — `EventIn` has `title`, `description` (both required) and
  optional `imageUrl`, `category`, `eventDate`, `venue`, `price`. The palette is **derived**, never
  supplied — do not add a theme field to the request schema.
- The poster generator uses **no LLM** — deterministic templating, no cassettes, no provider calls.
  Keep it that way.
- The orchestrator wraps exceptions into `status:"error"`. Artwork generation must not be able to
  raise for any valid `EventIn`; it is pure string-building over hashed integers.

### Your Task

**1. New module — `src/promokit/generators/artwork.py`.** Pure functions. No browser, no LLM, no
network, no I/O. Mirror `build_poster_html`'s style: unit-testable in isolation.

- A seed derived from the event's identity — normalised `title`, plus `category` when present.
  **Use `hashlib` (e.g. `blake2b`), never the builtin `hash()`.** Python salts `hash()` per process
  via `PYTHONHASHSEED`, so a builtin-hash seed produces different posters on every run and silently
  breaks §12 determinism and your own EV-5 distinctness assertion. This is the single most likely
  bug in the change — say so in the docstring.
- A `Palette` (frozen dataclass: `bg`, `fg`, `muted`, `accent`) and a hand-curated tuple of roughly
  eight of them. Curate for contrast by eye — do not compute palettes at runtime. Selection is by
  stable hash of the lowercased `category` when there is one, so every "Music" event shares a look;
  no category falls back to the title seed.
- `build_artwork_svg(event) -> str` — seed a `random.Random(seed)` **explicitly** (§12: if the
  system uses randomness, seed it) and emit inline SVG markup: a flat base fill, then a handful of
  large shapes from one of a few pattern families, coloured along a ramp between `accent` and `bg`,
  optionally with a low-opacity grain overlay. Use `viewBox="0 0 1080 880"` with
  `preserveAspectRatio="xMidYMid slice"` so it scales like `object-fit: cover` regardless of the
  panel height. The SVG must contain **only** numbers and hex colours from your own tables — no
  event-derived strings. Nothing to escape, and no path for input to leak into the artwork.
- `build_theme_css(event) -> str` — a `:root { … }` override block emitting the palette's colours.
  Without this the fixed amber kicker clashes with a generated hero; with it, FR-3's "per-template
  styling is exposed as CSS variables" finally has a code path that uses it.

**2. Template — `templates/poster/default.html`.** Add two placeholders, both harmless no-ops for
any template that omits them (that absence is the opt-out — no config flag):

- `{{THEME_STYLE}}` in `<head>`, **after** the existing `<style>` block so the overrides win.
- `{{ARTWORK_BLOCK}}` inside `.poster__hero`, **before** `{{IMAGE_BLOCK}}`.

Add a `.poster__artwork` rule positioning the SVG `absolute; inset: 0; width: 100%; height: 100%`.
**The class must not be `.poster__img`** — `_IMAGE_SETTLED_JS` and `_DROP_IMAGE_JS` select that one,
and the artwork has to survive the image being dropped. Remove the hero's hard-coded
`linear-gradient`; the SVG replaces it. Update the template's header comment to describe the new
placeholders.

**3. Generator — `src/promokit/generators/poster.py`.** Fill the two new placeholders in
`build_poster_html` (~4 lines). Nothing else in the file changes.

**Layer, don't replace.** The artwork always renders; the `<img>` sits *over* it when supplied. That
single decision is why you can leave `_request_guard`, `_settle_image`, and the whole render flow
untouched — all three existing failure paths (no URL, policy-rejected, load timeout) reveal the
artwork underneath for free. If you find yourself editing the route guard or the settle logic, stop:
your layering is wrong.

**4. Requirements — `docs/promo-kit-requirements.md`.** FR-3 currently says nothing about generated
or fallback imagery; the project rule is that requirements are the source of truth, so the review
gate needs a spec to check you against. Add a **short** subsection under FR-3 recording the
decision: artwork is deterministically derived from the event, generated offline with no image
model and no network call, and a host-supplied image still wins when it loads. Record the outcome,
not the implementation — do not paste your palette table into the spec.

**5. Tests.**

- `tests/unit/test_artwork.py` (**new**) — pure and fast, no browser:
  - Same event → byte-identical SVG across repeated calls (§12 determinism).
  - Different titles → different SVG. This is the assertion that the whole change exists for.
  - Same `category` with different titles → same palette; different categories generally differ.
  - Missing `category` → still deterministic, no crash.
  - The SVG contains none of the event's `title` / `description` / `venue` text (no input leakage;
    nothing needing escaping).
  - Every palette clears a WCAG relative-luminance contrast threshold for `fg` on `bg`. A ~10-line
    pure helper in the test file is enough. This is the check that stops an illegible palette
    shipping, and no other test would catch it.
- `tests/eval/test_ev5_poster.py` (**EV-5**) — the existing per-event assertions (1080×1350,
  non-empty, no overflow, title not clipped) must stay green **unchanged**. Add one test that
  renders the whole golden set and asserts the PNG digests are **all distinct**. Note what that
  assertion is worth: against today's `main` it would fail seventeen ways.
- `tests/integration/test_poster.py` — expected to pass unchanged, but **verify rather than
  assume**. In particular the test asserting that an image which never arrives yields a poster
  byte-identical to the no-image render still holds *only if both events share a title*, since the
  title feeds the seed. Read it and confirm; if the fixture varies the title, the assertion's
  meaning has legitimately changed and you should say so rather than quietly editing it. The three
  policy-refusal cases (`169.254.169.254`, `127.0.0.1`, `file:///etc/passwd`) must still return
  `status:"ok"`.

### Do Not Touch

- `src/promokit/config.py`, `schemas.py`, `brandvoice.py`, `app.py`, `browser.py`,
  `generators/base.py` — **frozen**; read only. No new setting, no new schema field.
- `src/promokit/generators/{social,email,landing}.py` — not your domain.
- `src/promokit/orchestrator.py`, `providers/**` — not your domain. The poster path is LLM-free and
  stays that way.
- `tests/eval/golden/events.json` — **frozen**. Your distinctness assertion must hold against the
  golden set as it stands; do not add or edit an event to make it pass.
- `render_poster`, `_render_page`, `_render_html`, `_request_guard`, `_settle_image`,
  `_resolve_template_id`, `available_templates`, `_MEASURE_JS`, `_data_url`, `PosterGenerator` in
  `poster.py` — the image-security and render-lifecycle work is settled. Only `build_poster_html`
  changes.
- `templates/email/**` — different asset.
- Cassettes under `tests/eval/cassettes/**` — this phase touches no prompt and must invalidate none.
  If you think you need `PROMOKIT_RECORD=1`, you have gone out of scope.

### Verification

Record the gate baselines on `main` **before** you start, then confirm they only move by the tests
you added:

```bash
make check
# → all green, including the new tests/unit/test_artwork.py

make test-eval
# → all green; EV-5 unchanged across all 18 golden events, plus the new distinctness test

uv run pytest tests/eval/test_ev5_poster.py -q
# → every poster 1080x1350, non-empty, title neither clipped nor overflowing,
#   and all 18 PNG digests distinct

uv run pytest tests/integration/test_poster.py -q
# → passes unchanged; policy-refused URLs still yield status:"ok"

uv run pytest tests/unit/test_artwork.py -q
# → passes; determinism, distinctness, palette stability, contrast, no input leakage
```

**This is a visual feature — look at the output.** A green EV-5 proves the posters are the right
size and mutually distinct, not that they look good. Render a handful and read the PNGs:

```bash
uv run python - <<'PY'
import asyncio, json, pathlib
from promokit.generators.poster import render_poster
from promokit.schemas import EventIn

golden = json.loads(pathlib.Path("tests/eval/golden/events.json").read_text())
async def main():
    for rec in golden[:6]:
        r = await render_poster(EventIn(**rec["event"]))
        pathlib.Path(f"/tmp/poster-{rec['id']}.png").write_bytes(r.png)
        print(rec["id"], len(r.png))
asyncio.run(main())
PY
```

Confirm each event gets distinct, legible artwork and that the panel accent agrees with the hero.
Then **run the script twice and diff the bytes** — identical output across two separate processes is
what catches an accidental builtin `hash()` or an unseeded `random`, and no single-process test
will.

Do not add an image model, a stock-photo API, a new poster template, a new poster size, or a
per-request theme override.
