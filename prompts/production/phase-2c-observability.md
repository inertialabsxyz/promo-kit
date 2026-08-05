# Step 2c — Phase 2c: Observability, cost accounting & provider retry

**Branch:** `feat/prod-phase-2c-observability`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2a (Social), 2b (Poster), 2d (Deploy)

**Prompt:**

You are making promo-kit **observable**. Read `docs/production-checklist.md` **Blocker 5** (nothing
is observable) and **Blocker 6** (provider retry unconfigured), plus **requirements NFR-4**
(structured logs and basic metrics), **NFR-5** (cost-aware / token usage), **NFR-6** (no secrets in
logs), **EV-14**, and **architecture §11** (failure handling: retry with backoff, correlation id on
every failure).

Both requirements are currently *declared and unimplemented*: `structlog` is a declared dependency
with **zero usages in `src/`**, and `Completion` carries `input_tokens`/`output_tokens` that
**nothing reads**. In production this means a generator failing soft is completely invisible — the
host receives a `status:"error"` string and nobody else ever knows. That is exactly how Blocker 2's
100%-social-failure rate stayed hidden.

### Context (what you can rely on)

- `src/promokit/observability.py` — **your stub**, created by Phase 1 as an inert no-op marked
  `# Phase 2c stub — owner implements`. It exposes `configure_logging()`, a correlation-id helper,
  and request/asset event helpers, and **`app.py` already calls them from its middleware**. Yours
  to implement; keep the signatures stable, because `app.py` is frozen.
- `src/promokit/orchestrator.py` — yours this step. `build_promo_kit` fans out to four generators
  via `asyncio.gather`, each wrapped by `_run_generator` in `asyncio.wait_for(...,
  asset_timeout_seconds)`. `_run_generator`'s `except Exception` swallows **every** generator
  failure into `_error_asset(name, exc)` and emits nothing — the single most important place in the
  service to log. `regenerate` dispatches one asset through `REGISTRY`.
- `src/promokit/providers/llm.py` — yours this step. `Completion(text, input_tokens,
  output_tokens)`; `AnthropicProvider.__init__` builds `AsyncAnthropic(api_key=...)` with **no
  explicit `max_retries`** (the SDK's own default of 2 is inherited by accident), and `complete()`
  returns usage that is discarded by every caller.
- `src/promokit/config.py` (**frozen**) — Phase 0 added `provider_max_retries` (**1**) and
  `provider_timeout_seconds` (**35.0**) and raised `asset_timeout_seconds` to **45.0**; Phase 1
  added `log_level` and `log_json`. Read them; add nothing. **The two provider settings are inert
  until you wire them** — nothing in `src/` reads either one today, which is exactly the gap task 6
  closes.
- `src/promokit/providers/context.py` (**frozen**) — `use_provider` / `get_provider` bind one
  provider per request; generators reach it through `get_provider()`.
- `docs/latency-baseline.md` — Phase 0's measured per-generator latency and token counts. Your
  retry window must fit *inside* `asset_timeout_seconds` given those numbers.
- `Settings` stores keys as `SecretStr`, so they are masked in reprs. That protection only holds if
  you never call `.get_secret_value()` into a log.

### Your Task

1. **Implement `src/promokit/observability.py`** with `structlog` (already a dependency). Provide:
   `configure_logging()` honouring `log_level`/`log_json`; a correlation id generated per request
   (accept and propagate an inbound `X-Request-ID` if present, otherwise generate one) held in a
   `contextvars.ContextVar` so any module can reach it without threading it through signatures; and
   helpers to emit a request-level and an asset-level event. Keep the signatures Phase 1 wired into
   `app.py`.
2. **Log one line per request** — method, path, status, total duration, correlation id — and **one
   per asset** — asset name, outcome (`ok`/`error`), duration, and for LLM-backed assets the input
   and output token counts.
3. **Log the fail-soft path explicitly** in `orchestrator._run_generator`. Every exception caught
   there must produce a `warning`/`error` event carrying the asset name, the exception type, the
   message, and the correlation id — distinguishing a timeout from a generator exception, as
   `_error_asset` already does. **Do not change the fail-soft behaviour itself**: the asset still
   becomes `status:"error"`, siblings still return, the response is still `200` (FR-9, EV-7). You
   are adding a log line, not changing control flow.
4. **Aggregate token usage per request** (NFR-5, EV-14). Sum `input_tokens`/`output_tokens` across
   every provider call in a request and emit it on the request-level log line. Use a context-local
   accumulator so generators need no signature change — the `LLMProvider` protocol in `llm.py` is a
   contract other phases depend on; do not add parameters to `complete()`.
5. **Scrub event free-text** (architecture §10). Log ids, lengths, outcomes and counts — not the
   event's title, description or brand-voice content. **Never log a provider key or the client API
   key**; add a test asserting neither appears in captured log output.
6. **Configure provider retry** (Blocker 6). Set **both** arguments explicitly on `AsyncAnthropic`:
   `max_retries` from `Settings.provider_max_retries` and `timeout` from
   `Settings.provider_timeout_seconds`. Today neither is passed, so the SDK's defaults apply by
   accident — `max_retries=2` and a **600s** per-request timeout, thirty times the budget it is
   supposed to fit inside, which is why a hung attempt currently surfaces as `generator timed out`
   rather than as a retried failure. `docs/latency-baseline.md` Conclusion 2 has the sizing and the
   arithmetic: the worst realistic path is a fast failure + backoff + one full completion
   (≈29s < 45s). Reproduce that arithmetic in a comment, and note the degenerate case — a hung
   first attempt burns the 35s per-attempt timeout, leaving no room for a retry, so `wait_for`
   fires at 45s and the asset fails soft. That is correct FR-9 behaviour, not a regression.
   `tests/unit/test_config.py` already guards the relationships between these three numbers; your
   test belongs in `tests/unit/test_providers.py` and should assert the adapter actually passes
   both values through.
7. **Resolve the §11 total-outage contract.** Architecture §11 says a total upstream outage should
   yield `502`; today an unreachable provider yields four `status:"error"` slots and a `200`.
   Decide which is correct, make code and doc agree, and **state the decision and its rationale in
   your PR description**. Prefer the existing fail-soft `200` unless §11's `502` is clearly better
   for the host — a partial kit is more useful than an error, and FR-9 is the stronger requirement.
   If you keep the `200`, note the doc line that needs amending; Phase 3 reconciles the docs.
8. **Tests.** `tests/unit/test_observability.py` — correlation id generated and propagated,
   inbound `X-Request-ID` honoured, secrets never present in output, event free-text scrubbed.
   `tests/unit/test_providers.py` — `max_retries` is set from config. Add an integration test that
   forcing one generator to fail produces both the `status:"error"` slot **and** a log event naming
   that asset (the regression test for the invisible-failure bug). Capture logs via structlog's
   testing helpers; assert on structured fields, not formatted strings.

### Do Not Touch

- `src/promokit/app.py` — **frozen**; Phase 1 already wired your middleware. If you think you need
  to edit it, your `observability.py` signatures drifted — fix those instead.
- `src/promokit/config.py`, `schemas.py`, `brandvoice.py`, `generators/base.py` — **frozen**;
  read only.
- `src/promokit/generators/**` — every generator belongs to another phase. Asset-level logging goes
  in the **orchestrator**, which already knows each asset's name, outcome and duration. Do not add
  log calls inside a generator.
- `src/promokit/providers/{cassette,stub,context}.py` — frozen; you own only `llm.py`. Cassette
  replay must stay byte-identical, or every other phase's tests break.
- `src/promokit/{browser,ratelimit}.py` — Phase 2b/2d stubs; leave as stubs.
- `tests/eval/cassettes/**` — replay only; do not record.
- **Do not add a metrics endpoint or a Prometheus client.** Structured logs plus one alert is the
  agreed scope — a metrics stack is explicitly deferred in `docs/production-checklist.md`
  §"Explicitly out of scope", with its own trigger.

### Verification

```bash
make check
# → all green, including the new observability and retry tests

make test-eval
# → 177 passed, 1 skipped — EV-7 (partial results) unchanged: fail-soft behaviour is untouched

uv run pytest tests/unit/test_observability.py tests/unit/test_providers.py -q
# → all pass

PROMOKIT_LOG_JSON=1 uv run pytest tests/integration -q 2>&1 | head -20
# → structured JSON lines; no API key, no event description text
```

Also confirm by hand: start the app, send one `POST /promokit` with a valid key, and check the logs
show one request line with a correlation id and total token counts, plus four asset lines with
per-asset durations. Then force one generator to fail and confirm the error is **logged**, not just
returned. Do not implement social concurrency, the browser pool, rate limiting, or the Dockerfile.
