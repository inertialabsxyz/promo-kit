# Step 3 — Phase 3: CI, end-to-end verification & docs

**Branch:** `feat/prod-phase-3-integration`
**Depends on:** Phases 2a, 2b, 2c and 2d all merged to main
**Runs in parallel with:** nothing — this is the final phase

**Prompt:**

You are completing promo-kit's production hardening. Read `docs/production-checklist.md` in full —
you are validating the **whole** document, not one blocker — with particular attention to
**Blocker 7** (no CI) and the **Critical path**. Your job is to automate the gates, prove the soft
contracts that the four parallel phases mocked rather than wired, reconcile the docs, and run a
scope sweep. **Your verification is the checklist's definition of done.**

### Context (what all prior phases delivered — you can rely on this)

- **Phase 0** — `docs/latency-baseline.md`: real per-generator latency, token counts, the
  brand-voice delta, the poster cold/warm delta, and a keep-or-change recommendation for
  `asset_timeout_seconds` and the retry window. It concluded 20s was wrong and **applied** the
  change: `asset_timeout_seconds` 20.0 → **45.0**, plus `provider_max_retries` (**1**) and
  `provider_timeout_seconds` (**35.0**). Note this means `docs/production-checklist.md` still
  describes a 20s budget in ~8 places (critical path, blocker 2, blocker 6's "a retried 429 can
  consume the whole 20s budget", and blocker 8's "proxy timeouts above the ~20s worst case", which
  should now read ~45s) — reconciling those is part of task 5.
- **Phase 1** — input bounds on `EventIn`/`Options`/`RegenerateOptions` with a `platforms`
  allowlist (Blocker 4); `resolve_brand_voice` now **async** with a scheme/private-host policy and
  a body cap; all new settings frozen in `config.py`; issues **#5** and **#6** fixed in
  `tests/conftest.py` and `tests/integration/test_social_api.py`; and the three stub modules
  (`browser.py`, `observability.py`, `ratelimit.py`) created and wired into a now-frozen `app.py`.
- **Phase 2a** — `SocialGenerator.generate` fans platforms out with `asyncio.gather`, preserving
  `instagram`-then-`x` ordering; a unit test asserts the calls overlap (Blocker 2 / issue #4).
- **Phase 2b** — one Chromium launched at startup and reused, renders bounded by
  `max_concurrent_renders`, the remote-image race fixed, `imageUrl` restricted by the same host
  policy as brand-voice URLs (Blocker 3).
- **Phase 2c** — `structlog` wired: one request line with a correlation id and aggregated token
  counts, one line per asset, and an explicit log on the orchestrator's fail-soft path; provider
  `max_retries` set from config (Blockers 5 + 6).
- **Phase 2d** — `Dockerfile` + `.dockerignore` + `make docker-build`/`docker-run`, per-key rate
  limiting returning 429, and `docs/deployment.md` (Blockers 1 + 8).

Both gates are green on `main`: `make check` and `make test-eval`.

### Your Task

1. **Add CI** (Blocker 7) — `.github/workflows/ci.yml`. Run `make check` on every push and pull
   request. Run `make test-eval` on pull requests that touch `src/promokit/generators/**`,
   `src/promokit/providers/**`, `src/promokit/schemas.py`, or any prompt — it replays cassettes and
   runs fully offline (177 tests in ~15s), so it is CI-safe. Pin the Python version to the one
   Phase 2d chose for the container, so CI and production agree. Install the Playwright Chromium
   runtime (EV-5 renders a real poster). **`PROMOKIT_RECORD` must never be set in CI** — assert this
   explicitly rather than relying on it being absent, since a recording pass makes live billed
   calls and rewrites committed cassettes. Also build the Docker image in CI so Blocker 1 stays
   true.
2. **Validate the soft cross-phase contracts** that parallel phases could only mock — this is the
   integration work no earlier phase could do. Add
   `tests/integration/test_production_contract.py` covering:
   - **The four-slot smoke test** deferred by Phase 2d: a full `POST /promokit` returns all four
     slots `status:"ok"` (cassette-replayed), with social carrying three cadences per platform.
     This is the assertion that Phase 2a's fix and Phase 2d's container jointly exist to make true.
   - **Fail-soft plus observability together**: force one generator to fail and assert the other
     three still return, the failed slot reports `status:"error"`, the response is `200` (FR-9,
     EV-7) **and** a log event names the failed asset. Phase 2c tested the log; Phase 1 tested the
     fail-soft; nobody has tested that both hold at once.
   - **Rate limiting does not break the kit**: a request inside the limit still returns a full kit
     and its correlation id appears in the logs.
   - **Bounded input end to end**: an over-cap title and a bad platform each return a structured
     `400`, never a `500`, through the real app (EV-6, FR-10).
3. **Run the live smoke test manually** against the built container with a real key, per Blocker 1's
   final item: `POST /promokit` over HTTPS returns four `status:"ok"` slots and the poster `data:`
   URL decodes to a 1080×1350 PNG. Record the result — including the measured response size — in
   your PR description. This is the one check that cannot be automated offline.
4. **Reconcile the documentation.** Update `README.md` for everything that changed: the new
   `PROMOKIT_*` settings in the Configuration table, the container as the deployment path (link
   `docs/deployment.md`), the rate-limit `429`, and the input bounds in the Errors section. If
   Phase 2c decided the architecture §11 total-outage `502` contract should read differently, amend
   `docs/promo-kit-architecture.md` §11 to match the code — code and doc must agree.
5. **Tick off `docs/production-checklist.md`.** Mark every completed item `[x]`. For anything not
   done, leave it unticked and add a one-line note saying why — an honest remainder is worth more
   than a fully-ticked document. Update the "Status at time of writing" paragraph to reflect the
   post-hardening state. **Also correct its stale 20s references** — the budget is 45s (see the
   Phase 0 note above); blocker 8's "proxy timeouts above the ~20s worst case" is the load-bearing
   one, since it is an instruction someone will follow when configuring the deploy.
6. **Run a scope sweep** against `docs/production-checklist.md` §"Explicitly out of scope". Confirm
   no phase introduced: a job queue or `202`/polling mode, an object store or CDN for posters, a
   Prometheus/metrics endpoint, Layer 2 rubric evals, persistence, publishing, multi-tenancy or
   billing, or extra poster templates and sizes. If any appeared, remove it and say so in your PR
   description — a deferred item pulled forward without a decision is a scope breach, not a bonus.
   Confirm each deferred item still has its recorded trigger.

### Do Not Touch

- `src/promokit/**` — **all of it**. Every source file belongs to a merged phase. Your job is to
  verify, automate and document, not to change behaviour. If integration reveals a genuine defect,
  fix it in a **separate, clearly-scoped commit** with a regression test, and name it in your PR
  description as a Phase 3 fix rather than folding it in silently.
- `tests/eval/golden/events.json` — **frozen**; read only.
- `tests/eval/cassettes/**` — replay only. **Never** run a recording pass: it makes live billed
  calls and rewrites committed cassettes.
- `tests/unit/**`, `tests/eval/test_ev*.py`, `tests/integration/*` other than your new
  `test_production_contract.py` — each belongs to a merged phase. Add your own file; do not edit
  theirs.
- `docs/latency-baseline.md` — Phase 0's record of what was measured; read only.
- `prompts/**` — working artifacts, git-ignored, not part of the shipped codebase.

### Verification

```bash
make check
# → all green. Baseline with all four Step 2 phases merged: 235 passed.

make test-eval
# → 186 passed (plus your new cases), 1 skipped
#   NOT 177 — the eval suite grew in Phase 1, which added EV-6 input-bound assertions for the
#   new schema caps. 186/1 is the baseline every Step 2 branch was verified against.

uv run pytest tests/integration/test_production_contract.py -q
# → all pass

make docker-build && make docker-run
# → image builds and serves; curl -fsS localhost:8000/health → {"status":"ok"}

gh workflow list && gh run list --limit 1
# → the CI workflow exists and its most recent run is green

grep -c "^- \[ \]" docs/production-checklist.md
# → every remaining unticked item has an adjacent note explaining why
```

The phase — and the hardening run — is done when: both gates pass in **CI** rather than only
locally; the container builds, serves, and returns four `status:"ok"` slots against a live key over
HTTPS; `docs/production-checklist.md` is ticked with honest notes on anything left; and the scope
sweep confirms nothing deferred was pulled forward.
