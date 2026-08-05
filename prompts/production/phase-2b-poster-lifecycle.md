# Step 2b — Phase 2b: Poster render lifecycle

**Branch:** `fix/prod-phase-2b-poster-lifecycle`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2a (Social), 2c (Observability), 2d (Deploy)

**Prompt:**

You are fixing promo-kit's **poster rendering resource model**. Read
`docs/production-checklist.md` **Blocker 3**, and `docs/latency-baseline.md` for the measured cold
-vs-warm render cost. Also read **requirements FR-3** (poster, 1080×1350, template selection),
**EV-5** (renders at declared dimensions, non-empty, no clipping/overflow) and **architecture §9**
(the ~300MB Chromium budget).

Your scope is the browser lifecycle and the poster generator. Three defects, one file boundary.

### Context (what you can rely on)

- `src/promokit/generators/poster.py` — yours. `_render_html` currently opens
  `async_playwright()` **and** `pw.chromium.launch()` on **every** render, closing it in `finally`.
  That is a full browser cold start per poster and several hundred MB resident per *concurrent*
  request, with no pooling and no cap: ten simultaneous `POST /promokit` calls mean ten Chromium
  processes, and the container OOMs before the per-asset timeout fires.
- `src/promokit/browser.py` — **your stub**, created by Phase 1 as an inert no-op marked
  `# Phase 2b stub — owner implements`. It exposes async startup/shutdown hooks and a
  render-acquire helper, and **`app.py` already calls the hooks from its lifespan**. This is yours
  to implement; keep the signatures stable, because `app.py` is frozen and you must not edit it.
- `src/promokit/config.py` (**frozen**) — Phase 1 froze `max_concurrent_renders` here. Use it;
  do not add your own setting and do not hard-code a number. Per the checklist's critical-path
  step 3, the concurrency and memory model was decided once, in Phase 1 — you implement against
  that decision.
- `poster.py` internals you keep: `POSTER_WIDTH`/`POSTER_HEIGHT` (1080×1350), `RenderResult`,
  `build_poster_html` (pure, HTML-escaped, unit-testable), `_resolve_template_id`, `_MEASURE_JS`
  (the title auto-shrink + layout metrics EV-5 asserts on), and `_data_url`.
- `_template_dir()` resolves `Settings.poster_template_dir` if it exists, else falls back to a
  repo-layout path. **Leave this function alone** — Phase 2d handles the container path by setting
  `PROMOKIT_POSTER_TEMPLATE_DIR`, which is configuration, not code.
- The poster generator uses **no LLM** — it is deterministic templating, so it has no cassettes and
  invents no facts (EV-8/D2).
- The orchestrator wraps exceptions into `status:"error"` — on unrecoverable failure **raise**.

### Your Task

1. **Implement `src/promokit/browser.py`.** Launch **one** Chromium on application startup and
   close it on shutdown, exposing it to renders. Guard concurrent renders with an
   `asyncio.Semaphore` sized from `Settings.max_concurrent_renders`. Handle the case where the
   browser died between requests (relaunch rather than failing every subsequent poster forever).
   Keep the hook signatures Phase 1 wired into `app.py` exactly as they are.
2. **Rewrite `_render_html` in `poster.py` to use it** — acquire from the pool instead of launching
   per request, create a fresh `page` (or context) per render so requests stay isolated, and always
   close the page. A render must never leak a page or hold the semaphore on failure.
3. **Keep the direct-call path working.** `render_poster` is called both through the API and
   directly by `tests/eval/test_ev5_poster.py`, which has no app lifespan. Make the browser
   accessor lazily start one if the lifespan has not run, so tests and one-off calls still work —
   and make sure the test suite does not leak a browser process between tests.
4. **Fix the remote-image race** (Blocker 3). `page.set_content(..., wait_until="domcontentloaded")`
   does **not** wait for `event.imageUrl` to load, so the screenshot can be taken before the event
   image paints — a silently image-less poster. Wait for the image to settle (e.g. `networkidle`,
   or an explicit wait on the `img` decode) under a **bounded timeout**, and fall back to rendering
   without the image rather than failing the asset when the image is slow or unreachable.
5. **Bound the image fetch.** A host-supplied `imageUrl` is currently fetched by the browser with
   no timeout and no restriction. Apply the same policy Phase 1 established for brand-voice URLs in
   `brandvoice.py` — read that module and mirror its scheme check and private/loopback/link-local
   host rejection, using the `Settings` fields Phase 1 froze. An image that fails the policy is
   skipped (the template already renders cleanly with no image block); it does **not** fail the
   poster. Do **not** edit `brandvoice.py` — it is frozen; reuse or re-express its policy.
6. **Tests.**
   - `tests/integration/test_poster.py` — assert the browser is reused across two sequential
     renders (one launch, not two), and that concurrent renders never exceed
     `max_concurrent_renders`.
   - Add a regression test for the image race: serve a **slow but reachable** local image and
     assert the rendered PNG actually contains it (e.g. the rendered pixels differ from the same
     poster rendered with no image). A test that only asserts "renders without crashing" would not
     have caught this bug.
   - Add a test that a private-host or bad-scheme `imageUrl` is skipped and the poster still
     returns `status:"ok"`.
   - `tests/eval/test_ev5_poster.py` (**EV-5**) must stay green: 1080×1350, non-empty, no clip or
     overflow across all 18 golden events.

### Do Not Touch

- `src/promokit/app.py` — **frozen**; Phase 1 already wired your lifespan hooks. If you think you
  need to edit it, your `browser.py` signatures drifted — fix those instead.
- `src/promokit/config.py`, `schemas.py`, `brandvoice.py`, `generators/base.py` — **frozen**;
  read only.
- `src/promokit/generators/{social,email,landing}.py` — other phases' domains.
- `src/promokit/{observability,ratelimit}.py` — Phase 2c/2d stubs; leave as stubs.
- `src/promokit/orchestrator.py`, `providers/**` — Phase 2c's this step.
- `templates/poster/**` — the templates are correct; this phase changes the render *lifecycle*, not
  the design. Adding a template is out of scope (checklist §"Explicitly out of scope").
- `Dockerfile` / `docs/deployment.md` — Phase 2d's. Sizing the container from your measurements is
  their task; just record the numbers in your PR description.

### Verification

```bash
make check
# → all green, including the new browser-reuse and image-race tests

make test-eval
# → 177 passed, 1 skipped; EV-5 green across all 18 golden events

uv run pytest tests/eval/test_ev5_poster.py -q
# → all pass: every poster 1080x1350, non-empty, title neither clipped nor overflowing

uv run pytest tests/integration/test_poster.py -q
# → passes; browser-reuse assertion fails if a per-request launch is ever reintroduced
```

Also confirm by hand: start the app, issue **five concurrent** `POST /promokit` requests, and check
with `ps` that the Chromium process count stays at one (plus its own children) rather than scaling
with the request count. Record peak RSS in your PR description — Phase 2d needs it to size the
container. Do not implement social concurrency, observability, rate limiting, or the Dockerfile.
