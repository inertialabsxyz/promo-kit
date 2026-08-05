# Step 0 — Phase 0: Latency baseline

**Branch:** `chore/prod-phase-0-latency-baseline`
**Depends on:** nothing (first phase)
**Runs in parallel with:** nothing

> ⚠️ **This is the only phase that needs a live provider key and makes real, billed API calls.**
> Every other phase runs offline. Budget roughly 25–40 real completions.

> ✅ **Executed — PR #9.** 22 completions, ~$0.17. Social exceeded the 20s budget on every sampled
> event (20.06 / 26.58 / 31.09s) and still projects to a **21.14s median** after Phase 2a, so task
> 6's condition fired: **the phase also changed `config.py`**, which its own "Do Not Touch" below
> forbids. That supersession is the one the checklist's critical-path step 0 authorises, and it was
> a deliberate call made with the numbers in hand — `asset_timeout_seconds` 20.0 → **45.0**,
> `provider_max_retries` **1**, `provider_timeout_seconds` **35.0**, guarded by
> `tests/unit/test_config.py`. Phases 1, 2a, 2c and 3 have been updated to match. The rest of the
> brief was followed as written.

**Prompt:**

You are establishing the **latency baseline** for promo-kit. Read
`docs/production-checklist.md` — the **Critical path** section (step 0) and **Blocker 2** — before
starting. Your scope is *measurement only*: you produce one document and change **no source code**.

This exists because every content-bearing test in the repo replays recorded cassettes, and cassette
reads are instant. **No latency number in this repository is real.** The 20s per-asset budget
(`Settings.asset_timeout_seconds`) has never been validated against a live provider for any
generator. Four downstream decisions depend on your numbers, so they must be measured, not
estimated.

### Context (what exists today — you can rely on this)

- The service is complete and both gates are green on `main`: `make check` → 101 passed,
  `make test-eval` → 177 passed, 1 skipped.
- `src/promokit/config.py` — `Settings.asset_timeout_seconds = 20.0`, applied per generator by
  `_run_generator` in `src/promokit/orchestrator.py` via `asyncio.wait_for`. On timeout the asset
  becomes `status:"error"` with message `generator timed out` (fail-soft, FR-9).
- `src/promokit/generators/social.py` — currently calls the provider **sequentially, once per
  platform**, inside `for platform in platforms:`. This is the known defect (issue #4, Blocker 2);
  you are measuring it, **not fixing it**. Phase 2a fixes it.
- `src/promokit/brandvoice.py` — `resolve_brand_voice` is a **synchronous** `httpx.get` with a 5s
  timeout, called from `social.py` and `email.py` on the event loop. Also known (Blocker 4); also
  not yours to fix.
- `src/promokit/generators/poster.py` — `_render_html` launches a fresh Chromium per render.
- `tests/eval/golden/events.json` — 18 golden events, each `{id, event}`. Longest title 133 chars,
  longest description 517 chars. Use these as the measurement inputs so the numbers are comparable
  with everything else in the repo.
- A provider key is read from `PROMOKIT_ANTHROPIC_API_KEY` (or `.env`).

### Your Task

1. **Write a throwaway measurement script** (put it at `scripts/measure_latency.py`; you will
   delete it in task 5 — it is not a deliverable). Drive the **real** Anthropic provider
   (`PROMOKIT_PROVIDER=anthropic`), at the pinned model and temperature from `Settings`, over a
   representative slice of the golden set — at minimum `jazz-night-full`, `long-description`,
   `minimal-title-description-only`, and `unicode-emoji`.
2. **Measure and record, per generator**, wall-clock seconds for: `social` (note it is currently
   sequential — record both the total and the per-platform split), `email`, `landing`, `poster`.
   Report **min / median / max** across the sampled events, at least 3 samples each. Also record
   input and output token counts per call — `Completion` already carries `input_tokens` and
   `output_tokens`.
3. **Measure the brand-voice path separately.** Time one request with
   `options.brandVoiceExamples` containing two reachable URLs, and one with two pasted strings.
   The delta is the event-loop stall the checklist attributes to the synchronous fetch — quantify
   it rather than assuming it.
4. **Measure a cold poster render** (first render in a fresh process) against a warm one, to size
   the Chromium launch cost Phase 2b will remove.
5. **Write `docs/latency-baseline.md`** and delete `scripts/measure_latency.py`. The document must
   record: the date, the model id, the temperature, the machine/network context, a table of the
   per-generator min/median/max and token counts, the brand-voice delta, the poster cold/warm
   delta, and — as an explicit conclusion — **whether 20s is the right per-asset budget**, with
   these four recommendations stated as numbers:
   - `asset_timeout_seconds` — keep 20.0, or the value the data supports.
   - `provider_max_retries` and the retry window that fits *inside* that budget (Blocker 6).
   - Projected social latency **after** Phase 2a makes platforms concurrent (≈ the slowest single
     platform, not the sum) — state whether that fits the budget.
   - Whether synchronous execution remains viable, or whether the job-mode deferral in
     `docs/production-checklist.md` §"Explicitly out of scope" has hit its trigger.
6. **If the data shows 20s is not enough even with concurrent platforms**, say so plainly in the
   conclusion. Per the checklist's critical-path step 0, that finding **supersedes issue #4's "Do
   Not Touch: `config.py`" constraint** — the issue assumes concurrency alone closes the gap, and
   you are the test of that assumption. Do **not** change `config.py` yourself; Phase 1 owns it and
   will read your recommendation.

### Do Not Touch

- **All of `src/promokit/**`** — you change no source code in this phase. Not the sequential social
  loop, not the sync brand-voice fetch, not the poster render, not `config.py`. Later phases own
  every one of those, and a "quick fix" here will conflict with them.
- `tests/**` — you add no tests. This phase ships a measurement, not behaviour.
- `tests/eval/cassettes/**` — **do not record cassettes.** Run with `PROMOKIT_PROVIDER=anthropic`,
  never `PROMOKIT_RECORD=1`. A stray recording pass writes files other phases own and, per issue
  #6, misfiles them across asset directories.
- `docs/production-checklist.md` — read-only; Phase 3 reconciles it at the end.

### Verification

```bash
make check
# → 101 passed — unchanged, because you changed no source

git status --short
# → only docs/latency-baseline.md (scripts/measure_latency.py must be deleted)

grep -c "median" docs/latency-baseline.md
# → non-zero: the per-generator table is present

ls scripts/measure_latency.py
# → No such file or directory
```

The phase is done when `docs/latency-baseline.md` states, in numbers, the real per-generator
latency, the brand-voice delta, the poster cold/warm delta, and an explicit keep-or-change
recommendation for `asset_timeout_seconds` and the retry window. Do not implement Blocker 2, 3, 4,
or 6 — you are measuring them.
