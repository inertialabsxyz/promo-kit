# Step 2d — Phase 2d: Poster generator

**Branch:** `feat/phase-2d-poster`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2a (Social), 2b (Email), 2c (Landing)

**Prompt:**

You are implementing the **Poster image generator** of promo-kit. The full specification is in
`docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`. Before writing code, read:
**requirements FR-3** (poster image; built-in configurable templates; 1080×1350 default), **FR-7**
(regeneration), **EV-5** (poster render), **EV-8** (fact grounding), **D4** (headless-browser CSS
templates); and **architecture §7 "Poster"** and **§9** (Chromium bundled in the image). Your scope
is *only* the poster generator, its HTML/CSS templates, and its tests. This is the heaviest phase.

### Context (what Phase 1 delivered — you can rely on this)

- `src/promokit/schemas.py` (**frozen**) — `EventIn`, `Options`, and
  `PosterAsset{status, imageUrl?, templateId?, message?}`. Your generator returns a `PosterAsset`
  with `status="ok"`.
- `src/promokit/generators/base.py` (**frozen**) — the `Generator` interface
  (`async def generate(event, options, hint=None) -> PosterAsset`) and the `REGISTRY` that already
  registers your class. Keep name/signature stable.
- `src/promokit/generators/poster.py` — **your stub**, currently
  `raise NotImplementedError("Phase 2d: poster")`. Yours to implement.
- `src/promokit/config.py` (**frozen**) — exposes the poster template dir; read it, do not edit it.
- Playwright is already a declared dependency; `make install` runs `playwright install chromium`.
  This generator does **not** use the LLM.
- The orchestrator wraps exceptions into `status:"error"`; on unrecoverable failure, **raise**.

### Your Task

Implement `src/promokit/generators/poster.py` per **architecture §7 "Poster"**, **FR-3**, **D4**:

1. Author at least one built-in template under `templates/poster/` as **HTML + CSS**, rendering at
   the **v0 default 1080 × 1350 px (4:5 portrait)**. Per-template styling (brand colours, fonts,
   logo) is exposed as **CSS variables** (D4). Selectable by `templateId` (default `"default"`).
2. Fill the template with the event **image, title, and date**. Handle variable-length copy: text
   must **wrap** and must **not clip or overflow** the poster bounds (EV-5) — rely on CSS layout.
3. Render the filled HTML to **PNG** via **Playwright (Chromium)**, at exactly 1080×1350.
4. Return the PNG per the architecture §9 note — either a hosted `imageUrl` or inline base64/data;
   set `templateId`. Do not invent event facts (EV-8, D2).
5. Apply the optional steering `hint` (FR-7) where it maps to a template/style choice, if sensible;
   otherwise it is a no-op for posters.

Tests (Playwright/Chromium required — these are integration-level):
- `tests/integration/test_poster.py` — render a golden event; assert the PNG decodes, is
  **non-empty**, and is **exactly 1080 × 1350**.
- `tests/eval/test_ev5_poster.py` (**EV-5**) — over the golden set (incl. long titles/descriptions),
  assert every render is 1080×1350, non-empty, and text does not clip/overflow (e.g. rendered
  content height ≤ canvas height / no overflow markers). Guard/skip cleanly if Chromium is not
  installed, and print an actionable message (`make install`).

### Do Not Touch

- `src/promokit/schemas.py`, `config.py`, `providers/**`, `generators/base.py`,
  `brandvoice.py` — **frozen**; read only.
- `src/promokit/generators/social.py|email.py|landing.py` — other phases; leave as stubs.
- `templates/email/**` — Phase 2b's domain.
- `src/promokit/orchestrator.py`, `app.py`, `auth.py` — read only.
- `tests/eval/golden/events.json` — **frozen**; read only.
- `tests/eval/test_ev2/3/4/1/8_*.py` — other phases own those.

### Verification

```bash
make install                     # ensure Chromium is present for rendering
make check
# → lint + mypy + tests pass; test_poster.py renders a 1080x1350 non-empty PNG

make test-eval
# → EV-5 (test_ev5_poster.py) green: every golden poster is 1080x1350, non-empty, no text overflow
```

Confirm `src/promokit/generators/poster.py` no longer raises `NotImplementedError`, and a
`POST /promokit` returns a `poster` slot with `status:"ok"` and a 1080×1350 image. Do not implement
social, email, or landing.
