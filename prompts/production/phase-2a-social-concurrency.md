# Step 2a — Phase 2a: Social concurrency

**Branch:** `fix/prod-phase-2a-social-concurrency`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2b (Poster), 2c (Observability), 2d (Deploy)

**Prompt:**

You are fixing the **highest-severity functional defect** in promo-kit: the social generator
exceeds its per-asset budget on live traffic, so the flagship asset fails soft to `status:"error"`
on every real request. Read `docs/production-checklist.md` **Blocker 2**, GitHub **issue #4**, and
`docs/latency-baseline.md` (Phase 0's measured numbers) before writing code. Also read
**requirements FR-2** (per-platform limits) and **FR-9** (fail-soft).

Your scope is `src/promokit/generators/social.py` and its unit tests. Nothing else.

### Context (what you can rely on)

- `src/promokit/generators/social.py` — the file you own. `SocialGenerator.generate` currently
  loops `for platform in platforms:` and `await`s `provider.complete(...)` **inside the loop**, so
  a request costs the *sum* of the round trips. Each iteration then calls `parse_variants` and
  `enforce_limits` and appends three `SocialVariant` entries.
- The default platform list is `["instagram", "x"]` (`Settings.platforms`, `Options.platforms`), so
  the two-call path is the **normal case, not an edge case**. Measured live over the golden set
  (`docs/latency-baseline.md`, the authoritative figures): Instagram **15.16–25.68s**, X
  **4.90–5.66s**, so social totals **20.06 / 26.58 / 31.09s** (min/median/max) today. Latency
  tracks *output* tokens almost linearly — Instagram is slow because it writes three captions of up
  to 2,200 chars.
- `src/promokit/config.py` (**frozen**) — `asset_timeout_seconds` is **45.0**, raised from 20.0 by
  Phase 0 on the strength of that measurement. Applied per generator by `_run_generator` in
  `orchestrator.py` via `asyncio.wait_for`; on timeout the asset becomes `status:"error"` with
  message `generator timed out`. Your projected post-fix figure is the **slowest single platform**
  rather than the sum: 15.16 / **21.14** / 25.68s.
- `src/promokit/brandvoice.py` (**frozen**) — Phase 1 made `resolve_brand_voice` **async**. Your
  file already `await`s it on the first line of `generate`; keep that await.
- `src/promokit/schemas.py` (**frozen**) — Phase 1 constrained `Options.platforms` to an allowlist
  (`instagram`, `x`) with a length cap, so you can trust the list you receive. `SocialVariant`
  (`variant`, `platform`, `text`) and `SocialAsset` (`status`, `variants`, `message?`) are
  unchanged.
- The orchestrator wraps exceptions into `status:"error"` — on unrecoverable failure **raise**; do
  not build the error object yourself.
- `tests/eval/cassettes/social/` — recorded replays. Your change alters **no prompt**, so every
  existing cassette key stays valid. If replay reports a missing cassette, a prompt drifted and
  that is a bug in your change.

### Your Task

1. **Fan out per platform.** Extract the per-platform work — build prompt → `provider.complete` →
   `parse_variants` → `enforce_limits` → three `SocialVariant`s — into a helper coroutine, and
   replace the sequential loop in `generate` with a single `asyncio.gather(*(...))` over
   `platforms`. Wall-clock becomes the slowest single platform rather than the sum.
2. **Preserve deterministic ordering.** Variant order currently follows platform order.
   `asyncio.gather` returns results in argument order — build `variants` by flattening the gathered
   per-platform lists in the original `platforms` order, not by appending as each call resolves.
   Output ordering must be byte-identical to today's.
3. **Keep failure semantics (FR-9).** Do not swallow exceptions in the helper, and do **not** pass
   `return_exceptions=True` to `gather`. A parse failure on any platform must still propagate out
   of `generate` so the orchestrator converts it to `status:"error"`.
4. **Do not change any prompt.** `build_system_prompt`, `build_user_prompt` and the platform rules
   text must be untouched — that is what keeps the recorded cassettes valid and EV-2 green.
5. **Do not touch the timeout — it has already been raised, and that does not reduce your job.**
   `config.py` is frozen. Phase 0 measured the live provider and raised `asset_timeout_seconds`
   from 20.0 to **45.0**, because social exceeded 20s on every sampled event *and* still projects
   to a **21.14s median** once its platform calls run concurrently — concurrency alone does not fit
   a 20s budget. So the escape hatch this task used to describe has already fired and been
   resolved; there is nothing left for you to flag on that point. What has not changed is the
   defect: a sequential sum of round trips is the wrong shape regardless of the budget it is
   measured against, and it is what stops the platform list scaling past two. Fix the shape. Do not
   edit `config.py` for any reason.
6. **Add the test that makes this class of bug visible** — `tests/unit/test_social.py`. Use a
   provider double whose `complete` sleeps briefly and records the start timestamp of each call.
   Assert that (a) the two platform calls **overlap** — max start minus min start is far below the
   combined sleep — and (b) the returned variants are still in `instagram`-then-`x` order with all
   three cadences per platform. This is the regression guard: no existing test can catch the
   original bug, because every content-bearing test replays cassettes and cassette reads are
   instant.

### Do Not Touch

- `src/promokit/config.py`, `schemas.py`, `brandvoice.py`, `app.py`, `generators/base.py` —
  **frozen** after Phase 1; read only.
- `src/promokit/orchestrator.py` — the per-asset timeout and fail-soft wrapping are intended
  behaviour, covered by EV-7, and are **Phase 2c's** file this step.
- `src/promokit/generators/{email,landing,poster}.py` — other phases' domains.
- `src/promokit/{browser,observability,ratelimit}.py` — Phase 2b/2c/2d stubs; leave them as stubs.
- `tests/eval/cassettes/**` — replay only. Do not record; do not edit.
- `tests/integration/test_social_api.py` — Phase 1 rewired its guard and provider; leave it alone.
- `tests/eval/test_ev2_social.py` — read only; it must stay green unmodified, which is your proof
  that the prompts are unchanged.

### Verification

```bash
make check
# → all green, including the new concurrency test in tests/unit/test_social.py

make test-eval
# → 177 passed, 1 skipped — EV-2 still green, proving prompts are unchanged and the existing
#   cassettes still resolve

uv run pytest tests/eval/test_ev2_social.py -q
# → 1 passed

uv run pytest tests/unit/test_social.py -q
# → all pass; the overlap assertion fails if the loop is ever re-serialised
```

Confirm that reverting only your `gather` change makes the new concurrency test fail — if it still
passes, the test is not actually measuring overlap. Do not implement observability, the browser
pool, rate limiting, or anything outside `generators/social.py` and `tests/unit/test_social.py`.
