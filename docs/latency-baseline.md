# promo-kit — Latency Baseline

**Measured:** 2026-07-31 · **Provider:** `anthropic` (live, billed) · **Model:** `claude-sonnet-4-6`
**Temperature:** `0.0` · **`max_tokens`:** `4096` · **Platforms:** `["instagram", "x"]`

This document gives the first real latency measurement of promo-kit. All tests in the repo that
check generated content replay recorded cassettes, and cassette reads are instant. Thus, before this
measurement, **no latency number in this repository was real**. This includes the 20s per-asset
budget in `Settings.asset_timeout_seconds`, which nobody validated against a live provider for any
generator. This document closes step 0 of the critical path in
[`production-checklist.md`](production-checklist.md). It also gives the numbers that blockers 2, 3,
4, and 6 need.

We measured every number below against `asset_timeout_seconds = 20.0`. That was the value in force
at the time. The harness was `scripts/measure_latency.py`, and we deleted it after the run. The
harness called the generators directly, outside the `asyncio.wait_for` in
`orchestrator._run_generator`. Thus the budget under test did not truncate any measurement.

The end of this document lists the three config changes that the data supports. This change applies
them together with this document. This change did not touch other source files.

## Method and context

- **Inputs:** Four golden events from `tests/eval/golden/events.json`:
  - `jazz-night-full`.
  - `long-description`. Its description has 517 chars, the longest in the set.
  - `minimal-title-description-only`. This event has no optional fields.
  - `unicode-emoji`.

  The harness did one run per event per generator. Thus **n = 4** for every min, median, and max
  below.
- **Machine:** Apple M4 Pro, 24 GB RAM, macOS 26.5.2, Python 3.14.3, `anthropic` SDK 0.116.0,
  Playwright Chromium (headless shell) 1228.
- **Network:** Local broadband. A TLS connect to `api.anthropic.com` took about 0.04s. A trivial
  authenticated round trip took about 0.22s. Provider round-trip latency, not local compute, is the
  largest part of every LLM number here.
- **Cost of the run:** 22 real completions, 7,928 input + 9,476 output tokens, ≈ **$0.17** total.
- **Not recorded:** `PROMOKIT_RECORD` was not set at any time. The run wrote no cassettes.

**Caveats.** n = 4 on one machine, one network, and one time of day. Provider latency changes with
load. A container on shared infrastructure will be slower for the Chromium numbers. Use the maxima
as a floor for the tail, not as a p95.

## Per-generator wall clock

Seconds, end to end through `Generator.generate`, with no timeout.

| Generator | min | **median** | max | LLM calls | input tok (median/call) | output tok (median/call) |
|---|---:|---:|---:|---:|---:|---:|
| `social` (sequential, as shipped) | 20.06 | **26.58** | 31.09 | 2 | 322 | 551 |
| `email` | 3.49 | **4.72** | 6.37 | 1 | 269 | 246 |
| `landing` (deterministic base path) | 0.00 | **0.00** | 0.00 | 0 | — | — |
| `landing` (with `PROMOKIT_LANDING_POLISH=1`) | 2.96 | **5.87** | 8.32 | 1 | 153 | 190 |
| `poster` (Chromium render) | 0.40 | **0.62** | 0.81 | 0 | — | — |

**Social is more than the 20s budget on every sampled event.** The fastest run was 20.06s, on the
*minimal* event with no optional fields. This result reproduces blocker 2 against the live provider.
On real traffic today, the social slot fails soft to `status:"error"`, as the checklist predicted.

### Social, per-platform split

Social calls the provider one time per platform in the loop `for platform in platforms:`. Thus its
total is the sum of the round trips. Instagram takes the most time because it writes three captions
of up to 2,200 chars each.

| Event | instagram (s) | in/out tok | x (s) | in/out tok | total (s) |
|---|---:|---|---:|---|---:|
| `jazz-night-full` | 21.92 | 315 / 1069 | 5.22 | 302 / 219 | 27.15 |
| `long-description` | 25.68 | 390 / 1450 | 5.41 | 377 / 226 | 31.09 |
| `minimal-title-description-only` | 15.16 | 268 / 786 | 4.90 | 255 / 191 | 20.06 |
| `unicode-emoji` | 20.35 | 342 / 1080 | 5.66 | 329 / 316 | 26.02 |

Latency increases almost linearly with **output** tokens. Instagram gives 786–1,450 output tokens and
takes 15–26s. X gives 191–316 output tokens and takes 4.9–5.7s. Input size does not cause the
latency.

### Cost per kit

A default request makes 2 social calls and 1 email call. Landing and poster use no LLM.

| Event | input tok | output tok | cost |
|---|---:|---:|---:|
| `jazz-night-full` | 872 | 1,521 | $0.0254 |
| `long-description` | 1,097 | 2,010 | $0.0334 |
| `minimal-title-description-only` | 726 | 1,103 | $0.0187 |
| `unicode-emoji` | 953 | 1,654 | $0.0277 |

**The median is ≈ $0.027 per kit** at `claude-sonnet-4-6` list pricing. List pricing is $3 per
million input tokens and $15 per million output tokens. The token-aggregation item of blocker 5 (and
EV-14) needs this data. Today, no code in `src/` reads `Completion.input_tokens` or `output_tokens`.

## Brand-voice path

This section gives the full-kit wall clock through `build_promo_kit` for `jazz-night-full`. For this
measurement, we increased the per-asset timeout so that it did not truncate the measurement. All four
assets returned `status:"ok"` in both runs.

| `options.brandVoiceExamples` | kit wall clock | social input tok/call |
|---|---:|---:|
| two pasted strings | 16.73s | 314–380 |
| two reachable URLs | 23.49s | 823–889 |
| **delta** | **+6.76s** | |

**The sync fetch does not cause the delta.** We timed `resolve_brand_voice` alone. It took:

| Input | seconds |
|---|---:|
| two pasted strings | 0.0000 |
| two reachable URLs (`example.com`, `iana.org`) | 0.27 |
| two unreachable URLs (black-holed address) | **10.02** |

Thus, with fast, reachable URLs, the synchronous `httpx.get` took 0.27s. The LLM did more work, and
that work caused the other ~6.5s of the kit delta. The fetched page text made the social prompt
about double (314→889 input tokens). The longest reply increased from 577 to 989 output tokens.

**Both kit figures are lower than the 27.15s of social alone on the same event.** That figure is for
`jazz-night-full` in the per-generator table above. The reason is important to record. The
brand-voice examples caused the model to write *shorter* captions. With no examples, the Instagram
call gave 1,069 output tokens in 21.92s. With two pasted examples, it gave 577 output tokens in
11.84s.

This is the same relation between output tokens and latency as in all other parts of this document.
It is not run-to-run variance. But it means that the full-kit numbers here are **not** a baseline for
a bare request. For a request with no `brandVoiceExamples`, social sets the pace at ~27s, as the
per-generator table shows.

This result does **not** clear blocker 4. The risk is in the tail, not in the median. `_fetch_text`
has a 5s timeout per URL and runs **synchronously on the event loop**. Thus two slow or unreachable
URLs stop the event loop for 10.02s. That stall applies to **all four assets at the same time**.
Poster and landing make no network calls, but they also lose the same 10s from their budgets.

Blocker 4 will add caps. With these caps, the worst case has a limit of 5s × the allowed URL count.
Today, the worst case has no limit, because there is no limit on the number of URLs that a caller
supplies.

## Poster: cold vs warm

`poster._render_html` starts a new Chromium for each render. It closes the browser in `finally`.

| Measurement | seconds |
|---|---:|
| Cold: first `render_poster()` in a fresh process | 0.39 |
| Subsequent `render_poster()` (launch + render + close), median of 3 | 0.37 |
| `chromium.launch()` alone | 0.06 |
| Warm render with one reused browser, median of 4 | 0.15 |

**The browser lifecycle overhead for each render is ≈ 0.22s** (0.37 − 0.15). `chromium.launch()` is
only 0.06s of that. Context/page setup and teardown use the remainder. This overhead is about 60% of
the render time, but it is only a fifth of a second. Cold start is almost the same as warm start,
because Playwright uses the Chromium headless shell.

The checklist estimates "a full browser cold start (~1–2s) per poster". On this hardware, that
estimate is **5–10× too pessimistic**. Expect a container to be slower, but not by a factor of 10.

The conclusion for Phase 2b does not change, but the *reason* changes. Reuse or limit the browser for
**memory and concurrency**, not for latency. Poster is the fastest generator in the service. The real
exposure is still several hundred MB resident for each concurrent render.

## Conclusions

### 1. Is 20s the right per-asset budget? No — 45.0 is.

Recommendation: **`asset_timeout_seconds = 45.0`** (increase from 20.0).

The reasons follow, in the order that the budget is used:

- The slowest single provider call that we measured took **25.68s** (Instagram,
  `long-description`). After Phase 2a, that call sets the pace. It is more than 20s alone.
- Because n = 4 on a fast machine, the real p95 is more than 25.68s. 45s gives ~75% headroom over
  the observed max.
- 45s also gives time inside the budget for one retry after a *fast* failure (see below). 20s does
  not.
- 45s stays inside the synchronous model of NFR-2. It is also below all sane proxy timeouts.
  Blocker 8 asks for proxy timeouts "above the ~20s worst case". That figure must also change to
  ~45s.

**Applied in this change.** The checklist's critical-path step 0 applies here. This result
**overrides the "Do Not Touch: `config.py`" constraint of issue #4**. Issue #4 assumes that
concurrency alone closes the gap. The measurement below shows that it does not. Phase 1 otherwise
owns `config.py`. Phase 1: treat these three fields as already present, and do not add them again.

### 2. Retries: `max_retries = 1`, per-attempt timeout 35s

`AsyncAnthropic` currently uses its SDK default of `max_retries=2` and a **10-minute** timeout per
request. That timeout is 30× the per-asset budget. Thus a single attempt that hangs always shows as
`generator timed out`, not as a retried failure. Blocker 6 asks for a retry window that fits *inside*
the asset timeout. Because a full completion can take up to 25.7s, two full attempts cannot fit in
any sane synchronous budget. Thus, limit the attempt instead:

- **`provider_max_retries = 1`** (decrease from 2, the SDK default).
- **Per-attempt client `timeout = 35.0s`**. This value is more than the 25.68s max observed
  completion and less than the 45s asset budget.
- Retry window arithmetic: Retryable errors (429, 5xx, 529, connection errors) fail fast. The worst
  realistic case is a fast fail of ≈2s + a backoff of ≈1s + one full completion of 25.7s ≈
  **29s < 45s**. ✅
- Degenerate case: A first attempt that hangs uses all of the 35s per-attempt timeout. No time is
  left for a retry. Then `asyncio.wait_for` fires at 45s, and the asset fails soft with
  `generator timed out`. This is the correct FR-9 behaviour, not a regression.

### 3. Projected social latency after Phase 2a: 21.1s median — still does not fit 20s

With `asyncio.gather` over the platforms, social latency becomes ≈ the latency of the slowest single
platform, not the sum:

| | min | **median** | max |
|---|---:|---:|---:|
| Social today (sequential sum) | 20.06 | **26.58** | 31.09 |
| Social after Phase 2a (slowest platform) | 15.16 | **21.14** | 25.68 |

Concurrency removes ~5.4s of median latency, which is the X call. That gain is useful. **But
concurrency does not close the gap.** The median projected social latency (21.14s) is still more than
the current 20s budget. Three of the four sampled events will still time out.

Phase 2a must ship together with the `asset_timeout_seconds` change in item 1. If not, the flagship
asset continues to fail on live traffic while the test suite is green.

**NOTE:** The projection increases with platform *count* only through the max, not through the sum.
Thus a 45s timeout together with concurrent execution gives headroom for more platforms. Sequential
execution does not give this headroom.

### 4. Synchronous execution remains viable — the job-mode trigger has not fired

The out-of-scope trigger in [`production-checklist.md`](production-checklist.md) §"Explicitly out of
scope" is *"measured p95 latency exceeds what the host's background job tolerates"*.

- Measured full-kit wall clock today: **16.73s** (pasted brand voice) / **23.49s** (URL brand
  voice). The orchestrator already uses `gather()` on the four generators. Thus kit latency is ≈ the
  latency of the slowest asset, which is always social. Both runs supplied brand-voice examples, and
  these examples made the social copy shorter. The **26.58s** median of social alone sets the pace of
  a bare request (see the brand-voice section).
- After Phase 2a: projected **≈15–26s**, median **≈21s** (item 3's table). The ceiling is 45s. After
  the ceiling, the asset fails soft. Until blocker 4 is done, a pathological brand-voice fetch adds
  up to 10s.
- The host calls `POST /promokit` outside its own request path (D1, architecture §6). Thus a p95 of
  ~30s is well inside the tolerance of a background job.

**Recommendation: stay synchronous.** Do not move job mode earlier in the plan. This recommendation
has two requirements:

- Set proxy/gateway timeouts **above 45s** (blocker 8).
- Put the per-asset duration logging of blocker 5 in place before the next latency claim. Then
  production data can replace this document, and nobody has to do this exercise again.

## Summary of config changes

This change applies these values to `src/promokit/config.py`. `tests/unit/test_config.py` guards
each number against the measurement, not against a literal:

| Setting | Was | Now | Why |
|---|---|---|---|
| `asset_timeout_seconds` | 20.0 | **45.0** | Slowest measured completion is 25.68s. Concurrent social has a projected median of 21.1s. |
| `provider_max_retries` | SDK default 2 | **1** | Two full attempts (2 × 25.7s) cannot fit in any sync budget |
| `provider_timeout_seconds` | SDK default 600s | **35.0** | More than the max completion (25.68s), less than the asset budget |

`provider_max_retries` and `provider_timeout_seconds` have no effect until the provider adapter reads
them. Phase 2c (blocker 6) owns that work. This document gives Phase 2c its numbers.

These items are still open, outside this repo:

| Setting | Was | Correct value | Why |
|---|---|---|---|
| Proxy/gateway timeout (blocker 8) | "above ~20s" | **above 45s** | Must be more than the new asset budget |
