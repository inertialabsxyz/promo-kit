# Step 1 — Phase 1: Foundation — contracts, config, boundary hardening, test-infra

**Branch:** `feat/prod-phase-1-foundation`
**Depends on:** Phase 0 merged to main (`docs/latency-baseline.md` exists)
**Runs in parallel with:** nothing — this phase freezes what every Step 2 phase compiles against

**Prompt:**

You are implementing the **foundation phase** of promo-kit's production hardening. Read
`docs/production-checklist.md` — **Blocker 4** (untrusted input), the **Sequencing** section
(issues #5 and #6), and the **Critical path** — plus `docs/latency-baseline.md` from Phase 0.
Also read **architecture §10 "Security & compliance"** (the "validated and length-bounded before
prompting" requirement you are satisfying) and **FR-8** (brand voice must degrade gracefully).

Your job is to set the shared contracts that four parallel agents will build against, and to close
the input boundary. You do **not** implement observability, rate limiting, the browser pool, or the
social concurrency fix — you create their stubs and freeze the settings they will read.

The service works today and both gates are green. Every commit you make must keep them green.

### Context (what exists today — you can rely on this)

- `src/promokit/schemas.py` — the Pydantic request/response contract. `EventIn` (`title`,
  `description` required; `imageUrl`, `category`, `eventDate`, `venue`, `price` optional),
  `Options` (`platforms`, `brandVoiceExamples`), `RegenerateOptions` (adds `tweakHint`). **Every
  string field is currently unbounded and `platforms` is a free-form `list[str]`.** These were
  frozen by the original build; you are making the deliberate, one-time change to them.
- `src/promokit/config.py` — `Settings` (`PROMOKIT_`-prefixed env vars, `SecretStr` for keys).
  Holds `provider`, `model`, `temperature`, `max_tokens`, `asset_timeout_seconds` (**45.0**, raised
  from 20.0 by Phase 0), `provider_max_retries` (**1**) and `provider_timeout_seconds` (**35.0**)
  — both added by Phase 0 and both inert until Phase 2c reads them — plus `platforms`,
  `poster_template_dir`, `cassette_dir`.
- `src/promokit/brandvoice.py` — `resolve_brand_voice(examples) -> list[str]`. Non-URL entries pass
  through; URL entries go through `_fetch_text`, a **synchronous** `httpx.get(url,
  follow_redirects=True, timeout=5.0)` with no scheme check, no private-IP block and no size cap.
  Failures are swallowed and the entry dropped — that fail-soft behaviour is required by FR-8 and
  must survive your change.
- Its two call sites: `src/promokit/generators/social.py` (first line of `generate`) and
  `src/promokit/generators/email.py` (in `generate`). Both call it **synchronously on the event
  loop**, inside the per-asset timeout — so a URL example stalls all four generators, not just its
  own.
- `src/promokit/app.py` — `create_app()` builds the FastAPI app: a `RequestValidationError` handler
  returning the structured 400 (EV-6/FR-10), `GET /health` (unauthenticated), and the two POST
  endpoints, each depending on `require_api_key` and `get_provider`. **There is no middleware and
  no lifespan today.**
- `src/promokit/orchestrator.py` — `build_promo_kit` fans out to four generators via
  `asyncio.gather`, each under `asyncio.wait_for(..., asset_timeout_seconds)`; any exception
  becomes that asset's `status:"error"` (FR-9, EV-7).
- `tests/conftest.py` — `KitCassetteProvider` (replay-only; searches every
  `tests/eval/cassettes/<asset>/` subdir), `LLM_BACKED_ASSETS = ("social", "email")`, and
  `cassettes_recorded()` — the **correct** predicate for whether a whole-kit replay is possible.
- `tests/integration/test_social_api.py` — has its own weaker guard, `_HAS_CASSETTES = any(
  SOCIAL_CASSETTE_DIR.glob("*.json"))`, and a `_social_cassette_provider()` pinned to the social
  directory. Both are defects; see tasks 5 and 6.
- `tests/eval/golden/events.json` — **frozen**, 18 events, longest title **133** chars, longest
  description **517** chars.

### Your Task

Work these in order — tasks 5 and 6 must land before task 2's caps, so a re-record (if one proves
necessary) happens on fixed test infrastructure.

1. **Add every remaining setting to `config.py` — all of them, now.** Later phases read these and
   must never add their own.

   > **Already applied by Phase 0 — do not re-add or re-derive these three.** Phase 0 raised
   > `asset_timeout_seconds` to **45.0** and added `provider_max_retries` (**1**) and
   > `provider_timeout_seconds` (**35.0**), because its measurement showed the 20.0 budget failed
   > every sampled live request and that concurrency alone does not close the gap — the supersession
   > the checklist's critical-path step 0 authorises. `tests/unit/test_config.py` guards them
   > against the measurement. Read `docs/latency-baseline.md` for the rationale; add the settings
   > below **around** them.

   Add, with sensible documented defaults:
   - Input bounds: `max_title_chars`, `max_description_chars`, `max_short_field_chars` (venue,
     price, category), `max_hint_chars`, `max_brand_voice_examples`, `max_brand_voice_chars`,
     `max_platforms`.
   - Brand-voice fetching: `brand_voice_fetch_timeout_seconds`, `brand_voice_max_bytes`,
     `brand_voice_allow_private_hosts` (default `False`).
   - Concurrency & memory, **decided once here** per the checklist's critical-path step 3:
     `max_concurrent_renders` (Phase 2b) and `rate_limit_per_minute` (Phase 2d).
   - Logging: `log_level`, `log_json` (Phase 2c).
2. **Bound the input at the boundary in `schemas.py`** (Blocker 4, architecture §10). Apply
   `Field(max_length=...)` / `Field(max_items=...)`-style constraints to `EventIn`, `Options` and
   `RegenerateOptions`, sourcing the numbers from `Settings`. Constrain `platforms` to an
   **allowlist** — `instagram` and `x` are the only supported values (FR-2) — and cap its length,
   so a request cannot fan out to N arbitrary platforms and N LLM calls.
   **Hard constraint: every cap must sit comfortably above the golden set's maxima (title 133,
   description 517) so that no golden event is truncated and no cassette is invalidated.** Prove
   it in task 8. A violation of a bound must surface as the existing structured **400**, never a
   500 (EV-6, FR-10) — the existing `RequestValidationError` handler already does this; verify, do
   not rewrite it.
3. **Make `resolve_brand_voice` async and safe** (`brandvoice.py`, Blocker 4 + the async half of
   Blocker 2):
   - Convert to `async def` using `httpx.AsyncClient`, so it no longer blocks the event loop.
   - Enforce a scheme policy (`http`/`https` only), **block private, loopback and link-local
     hosts** — resolve the host and check the resolved address, and re-check after each redirect,
     or disable redirects entirely — and cap the response body at `brand_voice_max_bytes`.
   - Cap the extracted text at `max_brand_voice_chars`.
   - **Preserve the FR-8 contract exactly:** a rejected, unreachable, oversized or empty URL is
     *skipped*, not fatal; pasted (non-URL) text always passes through unchanged. The base path
     must keep working with no network at all.
4. **Update the two call sites minimally** — `generators/social.py` and `generators/email.py` — to
   `await resolve_brand_voice(...)`. **This is the only change you make to either file.** Do not
   touch social's platform loop (Phase 2a owns it) or email's generation logic.
5. **Fix issue #5 in `tests/integration/test_social_api.py`.** Replace the local `_HAS_CASSETTES`
   with an import of `cassettes_recorded` from `conftest` (`tests/integration/test_promokit_e2e.py`
   already imports from `conftest` this way), use it in the existing `pytestmark` skipif, and update
   the skip reason to say cassettes for *every* LLM-backed asset are required. Keep the
   `not record_enabled()` half of the condition intact. Two of that module's three tests drive the
   full `/promokit` fan-out and therefore need email cassettes too; today a partial recording state
   makes them fail instead of skip.
6. **Fix issue #6 — per-asset record routing.** Extend `KitCassetteProvider` in `tests/conftest.py`
   so that when `record_enabled()` is true it resolves the target subdirectory from the request
   (map a distinctive system-prompt marker to an asset name, e.g. `"announcement emails"` → `email`,
   `"social media copywriter"` → `social`), falling back to a caller-supplied asset. **Replay
   behaviour must not change**: search every subdir, raise `FileNotFoundError` naming the root when
   nothing resolves. Then use it in `test_social_api.py` in place of `_social_cassette_provider()`,
   with `social` as the fallback. Finally, delete the single misfiled email-payload cassette from
   `tests/eval/cassettes/social/` — identify it by its `system` field, not its filename — after
   confirming the email equivalent already exists under `tests/eval/cassettes/email/`. Do not
   re-record anything.
7. **Create the Step 2 stubs and wire them into `app.py`, then leave `app.py` frozen.** This is
   what lets four agents work in parallel without touching the app. Each stub is an **inert
   no-op** — *not* a `NotImplementedError` — because the service must stay deployable and both
   gates must stay green at every phase boundary. Mark each `# Phase 2X stub — owner implements`:
   - `src/promokit/browser.py` — Phase 2b. Async startup/shutdown hooks and a render-acquire
     helper; the no-op version does nothing and the current per-request Playwright launch keeps
     working untouched.
   - `src/promokit/observability.py` — Phase 2c. `configure_logging()`, a correlation-id helper,
     and request/asset event helpers; the no-op version returns and logs nothing.
   - `src/promokit/ratelimit.py` — Phase 2d. A FastAPI dependency; the no-op version allows every
     request.
   Wire all three into `create_app()` now — lifespan calling the browser hooks, middleware calling
   the observability hooks, the rate-limit dependency on both POST routes — so that Phase 2b, 2c
   and 2d each implement **only their own module** and never edit `app.py`.
8. **Tests.** Extend `tests/unit/test_schemas.py` with the new bounds (at each cap, one over it,
   the platform allowlist accepting `instagram`/`x` and rejecting anything else) and confirm a
   violation yields the structured 400 rather than a 500 — add that to
   `tests/eval/test_ev6_validation.py`. Extend `tests/unit/test_brandvoice.py` for the async
   signature, private-host rejection, oversized-body rejection, redirect handling, and the
   unchanged FR-8 pass-through/skip semantics (mock the HTTP layer; **no test may touch the
   network**). Add a regression test for issue #5's skip behaviour and issue #6's record routing
   (with `PROMOKIT_RECORD=1`, a stubbed real provider and a `tmp_path` root, assert a social-shaped
   system prompt writes under `<root>/social/` and an email-shaped one under `<root>/email/`).

### Do Not Touch

- `src/promokit/generators/social.py` — beyond the single `await` on line ~180 (task 4). The
  sequential platform loop is **Phase 2a's**; leave it exactly as it is.
- `src/promokit/generators/poster.py` — Phase 2b's.
- `src/promokit/orchestrator.py`, `src/promokit/providers/**` — Phase 2c's.
- `Dockerfile`, `.dockerignore`, `Makefile`, `docs/deployment.md` — Phase 2d's (none exist yet).
- `.github/**`, `README.md` — Phase 3's.
- The three stubs you create — implement none of them. You write the no-op bodies and the `app.py`
  wiring, and stop.
- `tests/eval/golden/events.json` — **frozen**; read only. Do not add, remove or edit an event.
- `tests/eval/cassettes/**` — replay only. The one deletion in task 6 is the sole exception. **Do
  not run a recording pass** unless task 8 proves a cassette was genuinely invalidated; if it was,
  your caps are too tight — raise them instead.
- `docs/latency-baseline.md`, `docs/production-checklist.md` — read only.

### Verification

```bash
make check
# → all green; new schema-bound, brandvoice and cassette-routing tests pass

make test-eval
# → 177 passed, 1 skipped — UNCHANGED. Any "no cassette for this request" error means a cap
#   truncated a golden event: raise the cap, do not re-record.

uv run pytest tests/eval/test_ev6_validation.py -q
# → passes, including the new over-cap and bad-platform cases

mv tests/eval/cassettes/email tests/eval/cassettes/email.bak && \
  uv run pytest tests/integration/test_social_api.py -q; \
  mv tests/eval/cassettes/email.bak tests/eval/cassettes/email
# → 3 skipped (NOT failed) — issue #5 fixed

uv run python -c "
import json, pathlib
bad = [p.name for p in pathlib.Path('tests/eval/cassettes/social').glob('*.json')
       if 'announcement emails' in json.loads(p.read_text())['system']]
print('misfiled email cassettes in social/:', len(bad)); assert not bad"
# → misfiled email cassettes in social/: 0   — issue #6 fixed

uv run python -c "
import asyncio, promokit.brandvoice as bv
print(asyncio.iscoroutinefunction(bv.resolve_brand_voice))"
# → True   — the fetch no longer blocks the event loop
```

Confirm `curl`-ing `POST /promokit` with a 10,000-character title returns a structured **400**, and
with `platforms: ["nonsense"]` returns a **400** — not a 200 with an error slot, and never a 500.
Do not implement social concurrency, the browser pool, observability, retries, rate limiting, the
Dockerfile, or CI.
