# Step 2a — Phase 2a: The inspect UI

**Branch:** `feat/devtool-2a-inspect-ui`
**Depends on:** Phase 1 merged to `main`
**Runs in parallel with:** Phase 2b (CLI) — it owns `devtool/cli.py`, you own `devtool/static/`

**Prompt:**

You are implementing the **inspect UI** of the promo-kit dev console: the page a developer uses to
submit an event, read all four generated assets, and re-roll one of them with a steering hint.

The master spec for this build is `prompts/devtool/README.md`. Read **§1 (what it is for — you are
building job 1)**, **§2 (what it is NOT)** and **§6 (the dev server route table)** before writing
any code.

You own **`devtool/static/index.html`, `app.js`, `styles.css`** and one test. You write **no Python
in `devtool/`** — every route you need already exists.

### Context (what Phase 1 delivered — you can rely on all of it)

- `devtool/server.py` — the console's FastAPI app, `create_console_app()`, serving
  `devtool/static/` and these routes, all implemented and tested:
  - `GET /api/golden` → `[{id, event, options}]`, the 18 golden events from
    `tests/eval/golden/events.json`
  - `GET /api/config` → `{base_url, labeller, judged_assets, platform_limits}` where
    `platform_limits` is `{"instagram": {"chars": 2200, "hashtags": 30}, "x": {"chars": 280}}` —
    the EV-2 limits. **Read them from here; do not hardcode them in JS.**
  - `POST /api/run` ← `{event, options, event_id?}` → a stored `RunRecord`
  - `POST /api/regenerate` ← `{asset, event, options, event_id?}` → a stored `RunRecord` whose
    `response` is a **single asset object**, not a full kit
  - `GET /api/runs` → summaries, newest first; `GET /api/runs/{run_id}` → one full record
  - `GET /` serves your `index.html` (today it returns a 503 naming Phase 2a — that is you)
- `devtool/models.py` — `RunRecord` (frozen): `run_id`, `correlation_id`, `created_at`, `event_id`,
  `event`, `options`, `asset`, `hint`, `status_code`, `duration_seconds`, `response`.
- The wire shapes you are rendering, from `src/promokit/schemas.py` (read it — it is the contract):
  - `PromoKitResponse` → `{generatedAt, assets: {social, poster, landing, email}}`
  - `SocialAsset` → `{status, variants: [{variant, platform, text}], message}` where `variant` is
    `announce | mid | lastcall` and `platform` is `instagram | x`
  - `PosterAsset` → `{status, imageUrl, templateId, message}` — `imageUrl` is a
    `data:image/png;base64,...` URI, so it drops straight into an `<img src>`
  - `LandingAsset` → `{status, metaTitle, metaDescription, bodyHtml, jsonLd, message}`
  - `EmailAsset` → `{status, subject, bodyHtml, message}`
  - **Every asset carries its own `status`.** `"error"` on one asset with the other three `"ok"` is
    the normal, specified fail-soft behaviour (FR-9), not a broken response.
  - `EventIn` fields: `title`, `description` (required); `imageUrl`, `category`, `eventDate`,
    `venue`, `price` (optional). `Options`: `platforms` (allowlist: `instagram`, `x`),
    `brandVoiceExamples`. `RegenerateOptions` adds `tweakHint`.
- A `400` from the service is the structured envelope `{error: "validation_error", details: [...]}`
  and a `401` is a bad/missing key. Both arrive as an ordinary `RunRecord` with that `status_code`.
- `playwright` is a dependency and Chromium is installed (`make install`); the existing
  `tests/integration/test_poster.py` already drives it inside `make check`, so a browser test in
  your suite is consistent with the repo, not an escalation.

### Your Task

1. **`devtool/static/index.html`** — one page, no build step, no framework, no CDN. Vanilla HTML +
   ES modules. Structure:
   - a **preset picker** populated from `GET /api/golden`, which fills the form with that event;
   - an **event form** with every `EventIn` field, a platform multi-select limited to the two
     supported platforms, and a brand-voice examples textarea (one per line);
   - a **run header** showing `run_id`, `correlation_id`, `status_code` and `duration_seconds` —
     the correlation id is prominent, because the service does not echo one back and this is the
     only way to tie what you are looking at to its line in the service log;
   - **four asset panes**, always all four, each showing its own `status` and, on `"error"`, its
     `message` — never collapse a failed asset out of the layout, the whole point is seeing which
     one failed;
   - a **run history** list from `GET /api/runs` that reloads a previous run into the panes.

2. **`devtool/static/app.js`** — the fetch + render logic.
   - **Social pane:** variants grouped by platform, in `announce → mid → lastcall` order. Show each
     variant's **character count against that platform's limit** from `/api/config`, visibly marked
     when over. This is the single most useful debugging affordance on the page — EV-2 is a
     hard contract and seeing a caption sit at 279/280 is how you spot a prompt drifting.
   - **Poster pane:** `<img src="${imageUrl}">` plus `templateId` and the image's natural pixel
     dimensions read back off the loaded element. Dimensions matter: EV-5 asserts the render
     happens at declared size, and a poster that silently came back at the wrong size should be
     visible here.
   - **Landing pane:** `metaTitle` and `metaDescription` as text with their character counts,
     `bodyHtml` rendered, and `jsonLd` pretty-printed in a `<pre>`.
   - **Email pane:** `subject` as text, `bodyHtml` rendered.
   - **Rendering generated HTML — the security rule from README's shared conventions.** `bodyHtml`
     is LLM output. Render it **only** inside `<iframe sandbox srcdoc="...">` with no
     `allow-scripts`, and offer a raw-source toggle that shows the markup as escaped text. Never
     `innerHTML`, anywhere, for any value that came from the API. All text goes in via
     `textContent`.
   - **Per-asset regenerate:** each pane has a hint textbox and a button that `POST`s to
     `/api/regenerate` with that asset, the current form values and the hint, then replaces **that
     pane only** with the returned single-asset response and appends the new run to the history.
     This is the FR-7 steering loop; making it one click is the reason this page exists.
   - **Errors are shown, not thrown.** A `400` renders its `details` list readably; a `401` says
     the key is missing or wrong; a network failure says the service is not running at the
     `base_url` from `/api/config`. A developer hitting any of these should learn what happened
     from the page.
   - No secret is ever requested from or displayed in the browser. The key lives server-side in
     `devtool/client.py`; the page never sees one.

3. **`devtool/static/styles.css`** — plain CSS, no framework. Legible at a glance: four panes side
   by side on a wide screen, stacked when narrow; `status: "error"` unmistakable. Restraint is the
   brief — this is a dev tool (README §2), and time spent on visual polish is time not spent on the
   character counters.

4. **`tests/devtool/test_console_page.py`** — a Playwright test, following the pattern in
   `tests/integration/test_poster.py`. Serve `create_console_app()` with the client dependency
   overridden by a fake returning a fixed, hand-written kit — no network, no LLM, no live service.
   Assert:
   - all four panes render and each shows its status;
   - a social variant displays a character count matching the text, against the right platform
     limit, and the over-limit marking appears when the fake returns a 281-character X caption;
   - the poster `<img>` has a `src` starting `data:image/png;base64,` and reports its dimensions;
   - a fake kit with `poster.status == "error"` still renders the other three panes **and** shows
     the poster's `message` — this is the EV-7 fail-soft behaviour, seen from the UI;
   - clicking a pane's regenerate button issues one `POST /api/regenerate` carrying that asset name
     and the typed hint, and updates only that pane;
   - the email/landing `bodyHtml` lands in a sandboxed iframe and **not** via `innerHTML` — assert
     the iframe exists with a `sandbox` attribute that does not contain `allow-scripts`.

### Do Not Touch

- `src/promokit/**` — the service. Untouched by this entire prompt set.
- `devtool/models.py`, `client.py`, `golden.py`, `runs.py`, `server.py` — **frozen after Phase 1**.
  Every route you need exists. If you believe you need a new route or a changed response, stop and
  report it rather than editing a frozen file on a parallel branch.
- `devtool/cli.py` — Phase 2b's domain, running concurrently with you. Leave the stub alone.
- `devtool/labels.py` and `devtool/static/compare.html` / `compare.js` — Phase 3's domain. The
  three compare routes return `501` today; that is expected. **Do not build a compare view, a
  side-by-side, a rating control or a feedback form.** Recording preferences is Phase 3, and
  building it here would collide with the phase that owns the label contract.
- `Makefile`, `.gitignore`, `.dockerignore`, `pyproject.toml` — frozen after Phase 1.
- `tests/quality/**`, `tests/eval/**`, `tests/unit/**`, `tests/integration/**` — not yours.
- `README.md` — Phase 4's domain.

### Verification

```bash
make check
# → all prior tests plus tests/devtool/test_console_page.py pass; ruff and mypy --strict clean.

make test-eval
# → EXACTLY 186 passed, 1 skipped. Unchanged — you did not touch the service.

uv run pytest tests/devtool/test_console_page.py -q
# → passed

grep -rn "innerHTML" devtool/static/
# → no matches (every value from the API is rendered via textContent or a sandboxed iframe)
```

Manual smoke — the deliverable is a page a human uses, so look at it once:

```bash
PROMOKIT_API_KEY=devkey uv run uvicorn promokit.app:app --port 8000 &
PROMOKIT_API_KEY=devkey make console
# open http://127.0.0.1:8100
```
- pick `jazz-night-full` from the preset list → the form fills;
- submit → four panes populate; the run header shows `r-000N` / `console-r-000N`;
- each Instagram caption shows `N/2200`, each X caption `N/280`;
- the poster renders as an image with its pixel size shown;
- type "much more playful" into the social pane's hint box and regenerate → **only** that pane
  changes, and a new run appears in the history.

Confirm `GET /` no longer returns the Phase 2a 503, and that `devtool/cli.py`, `devtool/labels.py`
and the three compare routes are exactly as Phase 1 left them. Then follow
`.claude/rules/review-gate.md` and `.claude/rules/pull-requests.md`.
