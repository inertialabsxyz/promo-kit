# promo-kit — Latency Baseline

**Measured:** 2026-07-31 · **Provider:** `anthropic` (live, billed) · **Model:** `claude-sonnet-4-6`
**Temperature:** `0.0` · **`max_tokens`:** `4096` · **Platforms:** `["instagram", "x"]`

This is the first real latency measurement of promo-kit. Every content-bearing test in the repo
replays recorded cassettes and cassette reads are instant, so until now **no latency number in this
repository was real** — including the 20s per-asset budget in `Settings.asset_timeout_seconds`,
which had never been validated against a live provider for any generator. It closes step 0 of the
critical path in [`production-checklist.md`](production-checklist.md) and supplies the numbers
blockers 2, 3, 4, and 6 depend on.

Every number below was measured against `asset_timeout_seconds = 20.0`, the value in force at the
time. The harness (`scripts/measure_latency.py`, deleted after the run) called the generators
directly — outside `orchestrator._run_generator`'s `asyncio.wait_for` — so the budget under test
never truncated a measurement. The three config changes the data argues for are listed at the end
and are applied in the same change as this document; no other source file was touched.

## Method and context

- **Inputs:** four golden events from `tests/eval/golden/events.json` — `jazz-night-full`,
  `long-description` (517-char description, the longest in the set),
  `minimal-title-description-only` (no optional fields), `unicode-emoji`. One run per event per
  generator, so **n = 4** for every min/median/max below.
- **Machine:** Apple M4 Pro, 24 GB RAM, macOS 26.5.2, Python 3.14.3, `anthropic` SDK 0.116.0,
  Playwright Chromium (headless shell) 1228.
- **Network:** local broadband. TLS connect to `api.anthropic.com` ~0.04s; a trivial authenticated
  round trip ~0.22s. Provider round-trip latency, not local compute, dominates every LLM number here.
- **Cost of the run:** 22 real completions, 7,928 input + 9,476 output tokens, ≈ **$0.17** total.
- **Not recorded:** `PROMOKIT_RECORD` was never set; no cassettes were written.

**Caveats.** n = 4 on one machine, one network, one time of day. Provider latency varies with load,
and a container on shared infrastructure will be slower for the Chromium numbers. Treat the maxima
as a floor for the tail, not a p95.

## Per-generator wall clock

Seconds, end to end through `Generator.generate`, no timeout applied.

| Generator | min | **median** | max | LLM calls | input tok (median/call) | output tok (median/call) |
|---|---:|---:|---:|---:|---:|---:|
| `social` (sequential, as shipped) | 20.06 | **26.58** | 31.09 | 2 | 322 | 551 |
| `email` | 3.49 | **4.72** | 6.37 | 1 | 269 | 246 |
| `landing` (deterministic base path) | 0.00 | **0.00** | 0.00 | 0 | — | — |
| `landing` (with `PROMOKIT_LANDING_POLISH=1`) | 2.96 | **5.87** | 8.32 | 1 | 153 | 190 |
| `poster` (Chromium render) | 0.40 | **0.62** | 0.81 | 0 | — | — |

**Social exceeds the 20s budget on every sampled event** — the fastest was 20.06s, on the *minimal*
event with no optional fields. This is blocker 2 reproduced against the live provider: the social
slot fails soft to `status:"error"` on real traffic today, exactly as the checklist predicted.

### Social, per-platform split

Social calls the provider once per platform inside `for platform in platforms:`, so its total is the
sum of the round trips. Instagram dominates because it emits three captions of up to 2,200 chars.

| Event | instagram (s) | in/out tok | x (s) | in/out tok | total (s) |
|---|---:|---|---:|---|---:|
| `jazz-night-full` | 21.92 | 315 / 1069 | 5.22 | 302 / 219 | 27.15 |
| `long-description` | 25.68 | 390 / 1450 | 5.41 | 377 / 226 | 31.09 |
| `minimal-title-description-only` | 15.16 | 268 / 786 | 4.90 | 255 / 191 | 20.06 |
| `unicode-emoji` | 20.35 | 342 / 1080 | 5.66 | 329 / 316 | 26.02 |

Latency tracks **output** tokens almost linearly: Instagram emits 786–1,450 output tokens and takes
15–26s; X emits 191–316 and takes 4.9–5.7s. Input size is not the driver.

### Cost per kit

For a default request (2 social calls + 1 email call; landing and poster use no LLM):

| Event | input tok | output tok | cost |
|---|---:|---:|---:|
| `jazz-night-full` | 872 | 1,521 | $0.0254 |
| `long-description` | 1,097 | 2,010 | $0.0334 |
| `minimal-title-description-only` | 726 | 1,103 | $0.0187 |
| `unicode-emoji` | 953 | 1,654 | $0.0277 |

**Median ≈ $0.027 per kit** at `claude-sonnet-4-6` list pricing ($3 / $15 per million input /
output tokens). This is the data blocker 5's token-aggregation item (and EV-14) needs; nothing in
`src/` reads `Completion.input_tokens` / `output_tokens` today.

## Brand-voice path

Full-kit wall clock via `build_promo_kit`, `jazz-night-full`, with the per-asset timeout relaxed so
the measurement was not truncated. All four assets returned `status:"ok"` in both runs.

| `options.brandVoiceExamples` | kit wall clock | social input tok/call |
|---|---:|---:|
| two pasted strings | 16.73s | 314–380 |
| two reachable URLs | 23.49s | 823–889 |
| **delta** | **+6.76s** | |

**The delta is not the sync fetch.** Timed on its own, `resolve_brand_voice` took:

| Input | seconds |
|---|---:|
| two pasted strings | 0.0000 |
| two reachable URLs (`example.com`, `iana.org`) | 0.27 |
| two unreachable URLs (black-holed address) | **10.02** |

So with fast, reachable URLs the synchronous `httpx.get` cost 0.27s; the remaining ~6.5s of the kit
delta is the LLM doing more work — fetched page text roughly doubled the social prompt (314→889
input tokens) and the longest reply grew from 577 to 989 output tokens.

**Both kit figures are lower than social's own 27.15s on the same event** (`jazz-night-full`, in the
per-generator table above), and the reason is worth recording: supplying brand-voice examples made
the model write *shorter* captions. The Instagram call went from 1,069 output tokens / 21.92s with no
examples to 577 / 11.84s with two pasted ones. That is the same output-tokens-drive-latency
relationship as everywhere else in this document, not run-to-run variance — but it means the
full-kit numbers here are **not** a bare-request baseline. A request with no `brandVoiceExamples` is
paced by social at ~27s, as the per-generator table shows.

That does **not** clear blocker 4. The risk is the tail, not the median: `_fetch_text` has a 5s
per-URL timeout and runs **synchronously on the event loop**, so two slow or unreachable URLs stall
for 10.02s and that stall is charged to **all four assets simultaneously** — poster and landing,
which make no network calls of their own, lose the same 10s from their budgets. With the caps
blocker 4 will add, the worst case is bounded at 5s × the allowed URL count; today it is unbounded
in the number of URLs a caller supplies.

## Poster: cold vs warm

`poster._render_html` launches a fresh Chromium per render and closes it in `finally`.

| Measurement | seconds |
|---|---:|
| Cold — first `render_poster()` in a fresh process | 0.39 |
| Subsequent `render_poster()` (launch + render + close), median of 3 | 0.37 |
| `chromium.launch()` alone | 0.06 |
| Warm render with one reused browser, median of 4 | 0.15 |

**Per-render browser lifecycle overhead is ≈ 0.22s** (0.37 − 0.15) — `chromium.launch()` is only
0.06s of that; the rest is context/page setup and teardown. About 60% of render time, but only a fifth
of a second in absolute terms, and cold start is barely distinguishable from warm start because
Playwright uses the Chromium headless shell. The checklist's estimate of "a full browser cold start
(~1–2s) per poster" is **5–10× too pessimistic on this hardware**; expect it to be worse in a
container, but not by an order of magnitude.

The conclusion for Phase 2b is unchanged, but the *reason* changes: reuse or bound the browser for
**memory and concurrency**, not for latency. Poster is the fastest generator in the service; several
hundred MB resident per concurrent render is still the real exposure.

## Conclusions

### 1. Is 20s the right per-asset budget? No — 45.0 is.

Recommendation: **`asset_timeout_seconds = 45.0`** (up from 20.0).

Reasoning, in the order the budget is consumed:

- Slowest single provider call measured: **25.68s** (Instagram, `long-description`). That is the
  pacing item after Phase 2a and it already exceeds 20s on its own.
- n = 4 on a fast machine, so the real p95 is above 25.68s. 45s gives ~75% headroom over the
  observed max.
- 45s also leaves room for one *fast-failing* retry (below) inside the budget, which 20s does not.
- 45s stays inside NFR-2's synchronous model and below any sane proxy timeout (blocker 8 asks for
  proxy timeouts "above the ~20s worst case" — that figure needs updating to ~45s too).

**Applied in this change.** Per the checklist's critical-path step 0, this finding **supersedes
issue #4's "Do Not Touch: `config.py`" constraint** — the issue assumes concurrency alone closes the
gap, and the measurement below shows it does not. `config.py` is otherwise Phase 1's to write, so
Phase 1 should treat these three fields as already present rather than adding them again.

### 2. Retries: `max_retries = 1`, per-attempt timeout 35s

`AsyncAnthropic` currently runs with its SDK default of `max_retries=2` and a **10-minute**
per-request timeout — 30× the per-asset budget, so a single hung attempt is guaranteed to surface as
`generator timed out` rather than as a retried failure. Blocker 6 asks for a retry window that fits
*inside* the asset timeout. With a full completion costing up to 25.7s, two full attempts cannot fit
in any sane synchronous budget, so bound the attempt instead:

- **`provider_max_retries = 1`** (down from the SDK's 2).
- **Per-attempt client `timeout = 35.0s`** — above the 25.68s max observed completion, below the 45s
  asset budget.
- Retry window arithmetic: retryable errors (429, 5xx, 529, connection errors) fail fast. Worst
  realistic case is fast fail ≈2s + backoff ≈1s + one full completion 25.7s ≈ **29s < 45s**. ✅
- Degenerate case: a hung first attempt burns the 35s per-attempt timeout, leaving no room for a
  retry; `asyncio.wait_for` then fires at 45s and the asset fails soft with `generator timed out` —
  which is the correct FR-9 behaviour, not a regression.

### 3. Projected social latency after Phase 2a: 21.1s median — still does not fit 20s

With `asyncio.gather` over platforms, social becomes ≈ the slowest single platform rather than the
sum:

| | min | **median** | max |
|---|---:|---:|---:|
| Social today (sequential sum) | 20.06 | **26.58** | 31.09 |
| Social after Phase 2a (slowest platform) | 15.16 | **21.14** | 25.68 |

Concurrency removes ~5.4s of median latency — the X call — and that is worth having. **It does not
close the gap.** The median projected social latency (21.14s) still exceeds the current 20s budget,
and three of the four sampled events would still time out. Phase 2a must ship together with the
`asset_timeout_seconds` change in item 1, or the flagship asset keeps failing on live traffic with a
green test suite.

Note also that the projection scales with platform *count* only through the max, not the sum — so
raising the timeout to 45s and going concurrent leaves headroom for additional platforms, which
sequential execution does not.

### 4. Synchronous execution remains viable — the job-mode trigger has not fired

The out-of-scope trigger in [`production-checklist.md`](production-checklist.md) §"Explicitly out of
scope" is *"measured p95 latency exceeds what the host's background job tolerates"*.

- Measured full-kit wall clock today: **16.73s** (pasted brand voice) / **23.49s** (URL brand voice).
  The orchestrator already `gather()`s the four generators, so kit latency ≈ the slowest asset,
  which is always social. Both runs supplied brand-voice examples, which shortened the social copy —
  a bare request is paced by social's own **26.58s** median instead (see the brand-voice section).
- After Phase 2a: projected **≈15–26s**, median **≈21s** (item 3's table), with a 45s ceiling
  before the asset fails soft. A pathological brand-voice fetch adds up to 10s until blocker 4
  lands.
- The host calls `POST /promokit` off its own request path (D1, architecture §6), so a ~30s p95 is
  well inside what a background job tolerates.

**Recommendation: stay synchronous.** Do not pull job mode forward. Two things this does require:
proxy/gateway timeouts must be set **above 45s** (blocker 8), and blocker 5's per-asset duration
logging should be in place before the next latency claim is made, so this document can be replaced
by production data rather than a repeat of this exercise.

## Summary of config changes

Applied to `src/promokit/config.py` in this change, with `tests/unit/test_config.py` guarding each
number against the measurement rather than against a literal:

| Setting | Was | Now | Why |
|---|---|---|---|
| `asset_timeout_seconds` | 20.0 | **45.0** | Slowest measured completion 25.68s; concurrent social projects to 21.1s median |
| `provider_max_retries` | SDK default 2 | **1** | Two full attempts (2 × 25.7s) cannot fit any sync budget |
| `provider_timeout_seconds` | SDK default 600s | **35.0** | Above max completion (25.68s), below the asset budget |

`provider_max_retries` and `provider_timeout_seconds` are inert until the provider adapter reads
them — that wiring is Phase 2c's (blocker 6), and this document is where it gets its numbers.

Still outstanding, outside this repo:

| Setting | Was | Should be | Why |
|---|---|---|---|
| Proxy/gateway timeout (blocker 8) | "above ~20s" | **above 45s** | Must sit above the new asset budget |
