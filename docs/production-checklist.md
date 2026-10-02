# promo-kit — Production Checklist

**Scope:** what must be true before promo-kit can run as a **live plugin against the culture
centre's ticket system**, generating real assets for real events. Deliberately *not* the
multi-tenant SaaS bar — no billing, no accounts, no job queue, no object store. Those are §3
out-of-scope or Phase-2 concerns.

**Caller, as since agreed:** this checklist was written with the ticket system as promo-kit's
direct caller. In the agreed deployment the caller is promo-tor, which efimera ticket asks to
promote an event ([requirements D5](promo-kit-requirements.md#4-key-decisions)); where this
document says the ticket system calls or integrates with promo-kit, read "the host".

**Status — after the production hardening run.** All six delivery phases
([architecture §13](promo-kit-architecture.md#13-phased-delivery)) plus the hardening phases below
are merged. `make check` → **258 passed**. `make test-eval` → **186 passed, 1 skipped**. Both gates
now run in CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) on Python 3.12 — the
container's interpreter — rather than only on a laptop.

The original gap is closed: there **is** a container (`Dockerfile`, [`deployment.md`](deployment.md)),
there **are** structured log lines with a correlation id and token totals, the flagship social asset
returns inside its budget (measured, [`latency-baseline.md`](latency-baseline.md)), untrusted input
is bounded at the boundary, and the browser is launched once rather than per request.

**It has now run outside a test process.** The built image was driven with a live key: `200` in
19.3s, all four slots `ok`, poster decoding to 1080×1350, 532,731-byte response, 206MiB peak. That
run also found the one defect no offline test could — the email template resolving through a
repo-layout path that does not exist inside the image, so every email failed soft in the container
while the suite stayed green. It is fixed, regression-tested, and probed in CI.

**It is now deployed.** promo-kit runs on Vercel as a container-image Function, in the same team as
efimera ticket ([`deployment.md`](deployment.md#vercel--the-live-deployment)). That closed TLS, the
live auth and route-exposure check and the proxy limits; the notes on the remaining unticked items
say what the deployment did and did not settle.

**What remains could not be closed from a checkout, and the deployment did not close it either.**
Each unticked item below carries a note saying what it still needs. An honest remainder is worth
more than a fully-ticked document.

| Left to do | Blocker | Needs |
|---|---|---|
| Re-run the live smoke test **over HTTPS** with a provider key — done over HTTP on the container (all four slots `ok`) and over HTTPS on Vercel without a key (poster and landing `ok`) | 1 | `PROMOKIT_ANTHROPIC_API_KEY` set on the Vercel project ([command](deployment.md#the-live-key-smoke-test--run-this-by-hand)) |
| Load-test at real concurrency and measure peak memory | 3 | promo-tor's real concurrency (not built) and a memory measurement on the deployed instance |
| Size the instance for Chromium | 1 | the load test above |
| Confirm the host tolerates a ~500KB response | 8 | the host — promo-tor, which is not built |
| Alert on sustained per-asset `status:"error"` and `/health` failure | 5 | an alert over Vercel's runtime logs — none configured (the log signal exists) |
| Rate-limit rule in the Vercel Firewall on `/promokit*` | 8 | configuring it — the in-process limit is not a dependable spend bound on Vercel |

Closed by the deployment, and so no longer in that table: the route-exposure and `/docs` check on
the live host (blocker 8), TLS termination and the proxy timeout (blocker 8), and the request body
limit at the proxy (blocker 4 — at the platform's fixed 4.5MB, not the 1MB chosen here).

---

## Critical path — the go/no-go order

The eight blockers do not gate the pilot equally. For a single supervised event against the culture
centre's ticket system, work them in this order. Steps 0–3 gate a first watched run; the hardening
tail below gates *real* traffic (with one exception, noted there).

**Steps 0–3 and the whole hardening tail are complete in the repo.** What is written below is kept
as the record of *why* they were ordered that way — and because the two items that still gate the
pilot (the live smoke test, TLS) sit inside it. *TLS has since been closed by the Vercel
deployment; the smoke test is waiting only on the provider key being set there.*

0. ✅ **Measure real end-to-end latency, once, against the live provider** (blocker 2, final bullet).
   Every content test replays cassettes, so *no latency number in this repo was real*. This one
   measurement gated the per-asset budget for **all four** generators, the retry window (blocker 6),
   and the sync-vs-job deferral. It was done before any timeout-sensitive fix, and it showed the
   budget was wrong: see [`latency-baseline.md`](latency-baseline.md). The original 20s failed every
   sampled live request, so `asset_timeout_seconds` is now **45.0** — which duly **superseded issue
   #4's "Do Not Touch: `config.py`" constraint**, exactly as anticipated here. Every budget figure in
   this document is 45s, not 20s.
1. ✅ **Make the flagship asset actually return** — blocker 2 (issue #4) **plus blocker 4's async
   brand-voice fix, which shipped with it**. Social failed soft to `status:"error"` on every live
   request (~26s against the then-20s budget). The sync `httpx.get` in `resolve_brand_voice` ran on
   the event loop inside the same budget, so `gather()`-ing the platform calls alone would not have
   proved the budget; both landed together. Blocker 1's smoke test is now unblocked — it needs only
   a live key.
2. ✅ **Ship a deployable artifact** — blocker 1. `Dockerfile`, `.dockerignore`,
   `make docker-build`/`docker-run`, and [`deployment.md`](deployment.md). CI builds and serves the
   image on every change.
3. ✅ **Close the two resource-exhaustion paths** — blocker 3 (browser-per-request) and blocker 4
   (unbounded input · SSRF). The concurrency & memory model was decided once: `gather()`-ing social,
   one browser launched at startup, `max_concurrent_renders` bounding renders, and
   `rate_limit_per_minute` asking the same question at the edge. What is *not* done is verifying the
   resulting number — see blocker 3's load test.

**Then, in parallel — the hardening tail** (a supervised run is its own observability, so these gate
*real* traffic, not a first watched run — **except TLS termination in blocker 8, which gates any run
over a network**, since without it the API key crosses in plaintext): blocker 5 (observability, so a
silent 100% error rate *pages* rather than hides — the highest-value item here), blocker 6 (retry
window), blocker 7 (CI), blocker 8 (rate limiting, key rotation, TLS). All four are implemented; the
parts that require the deploy platform (alerting, TLS, proxy limits, secret store) are noted
in place.

Issue-level ordering (#4 / #5 / #6) is in the **Sequencing** section below.

---

## Who our persona is

**The culture centre's staff — via their ticket system.** A small, time- and labour-constrained
team running a custom self-owned Node/JS ticket system. Their bottleneck is not ticketing, it's
PR/marketing: every event means hand-building a social post, a poster, a web page, and an email
from scratch ([requirements §1](promo-kit-requirements.md#1-background)).

- **What they get:** four editable drafts per event, generated from the title and description they
  already type in — reviewed and approved by a human, never auto-published (D2).
- **Decisive moment:** *"an event went out across all four channels and I only spent 15 minutes
  editing"* — the §11 success metric. Their journey foregrounds the **drafts in their own edit UI**,
  not the API, the model, or the prompt.
- **Who actually integrates:** the host is the client, not a person — in the agreed deployment
  that is promo-tor, not the ticket system (requirements D5). It calls `POST /promokit` off its own
  request path, stores the JSON, and collects the staff's edits and approval through efimera
  ticket. promo-kit is a plugin with no coupling to its database or code (D1, NFR-1).
- **What they need that the test suite doesn't cover:** a deployable artifact, social copy that
  actually returns on live traffic rather than timing out, and enough logging that a failed asset
  is noticed by someone other than the person who happened to be watching.

Sources: [`docs/promo-kit-requirements.md`](promo-kit-requirements.md) §1, §6, §11 ·
[`docs/promo-kit-architecture.md`](promo-kit-architecture.md) §9, §10, §11.

---

## Blockers — must complete before the service faces a real host

### 1. There is no deployable artifact (NFR-8)

NFR-8 and [architecture §8/§9](promo-kit-architecture.md#9-deployment) both specify a single
containerised Python service bundling the Playwright Chromium runtime. There is now a `Dockerfile`
and [`deployment.md`](deployment.md); `uv run uvicorn` from a checkout is the development path, not
the deployment path.

- [x] Add a `Dockerfile` on a Playwright Python base image (e.g.
      `mcr.microsoft.com/playwright/python`) so Chromium and its system libs ship with the image —
      `make install`'s `playwright install chromium` step must be baked in, not run at boot.
      *Built on `mcr.microsoft.com/playwright/python:v1.61.0-noble`, matching the pinned
      `playwright` version; `playwright install chromium` runs at build time.*
- [x] Pin the Python version. `pyproject.toml` declares `requires-python = ">=3.11"` and mypy
      targets `3.11`, but the local `.venv` is **3.14** — the gate has never run on the version the
      container will use. Pick one, pin it in the image, and run `make check` on it.
      *3.12, the base image's interpreter. `UV_PYTHON_DOWNLOADS=never` keeps uv on it; the gate is
      green on 3.12 and CI pins the same version.*
- [x] Verify `templates/` ships inside the image and resolves.
      `poster._template_dir()` uses `Settings.poster_template_dir` if it exists, else falls back to
      `Path(__file__).parents[3] / "templates" / "poster"` — a **repo-layout** path that will not
      exist under a site-packages install. Set `PROMOKIT_POSTER_TEMPLATE_DIR` explicitly in the
      image and confirm `available_templates()` is non-empty at runtime, not just in tests.
      *Set to `/app/templates/poster`; `available_templates()` returns `{'default'}` in the running
      container, and CI asserts it on every build. **The same defect was live in `email.py`, which
      this item did not name:** it had no configured path at all, only the repo-layout constant, so
      the email slot failed soft on **every** request inside the image
      (`/app/.venv/lib/python3.12/templates/email/default.html`). Only the live smoke test below
      surfaced it — the offline suite runs from a checkout, where the fallback resolves by accident.
      Fixed in the integration phase: `email_template_dir` in config, `PROMOKIT_EMAIL_TEMPLATE_DIR`
      in the image, a regression test over both generators, and a CI probe of each in the image.*
- [x] Run as a non-root user; Chromium under root in a container is a needless privilege.
      *`USER pwuser`; `id -u` is `1001` in the running container, asserted in CI.*
- [x] Wire a container healthcheck to `GET /health` (already unauthenticated, already returns
      `{"status":"ok"}`) and use it for readiness/liveness on the platform.
      *`HEALTHCHECK` in the `Dockerfile`; platform probe guidance in `deployment.md`.*
- [ ] Size the instance for Chromium. Architecture §9 budgets ~300MB for the runtime; see
      blocker 3 — actual peak is per-concurrent-request, not per-container.
      *Still needs a load test, but no longer unmeasured: the live smoke test below peaked at
      **206MiB of the 1GiB limit (20%)** at concurrency 1, against §9's ~300MB estimate. `MEMORY=1g`
      therefore looks right for a single supervised event and is not yet justified for concurrent
      traffic — that is blocker 3's load-test item, which this one still depends on.*
      *On Vercel the instance size is not settled either: Vercel's docs give the Standard instance
      as **2GB / 1 vCPU**, but Vercel reports this deployment as a **1GB** container service, and
      which figure is the running Function's memory limit is not confirmed. Peak memory there is
      still unmeasured, so this stays open with the load test.*
- [ ] Smoke test the built image end to end: `POST /promokit` with a real key over HTTPS returns
      four `status:"ok"` slots, and the poster `data:` URL decodes to a 1080×1350 PNG.
      *Run against the built image with a live key — **all four slots `ok`**, poster decoding to
      **(1080, 1350)**, 394,530-byte PNG, six social entries (three cadences × two platforms),
      `200` in **19.3s**, 532,731-byte response. `401` without the header and `/health` `200`
      without one were confirmed on the same container. **It found a real defect** — the email
      template path above — which is the whole reason this item is not automatable away.
      **Unticked for one reason: it ran over plain HTTP against `localhost`, not HTTPS against a
      deployed host**, because TLS termination is blocker 8's still-open item and there is nothing
      to deploy to yet. Re-run it as written in
      [`deployment.md`](deployment.md#the-live-key-smoke-test--run-this-by-hand) once TLS is in
      front of a real instance; that is the only leg left. Everything not needing the key is
      asserted offline by `tests/integration/test_production_contract.py`.*
      *Re-run over HTTPS against the Vercel deployment **without a provider key**: `200`, `poster`
      `ok` and decoding to **(1080, 1350)**, `landing` `ok`, and `social` and `email` failing soft
      to `status:"error"` exactly as FR-9 specifies. **Still unticked for one reason:
      `PROMOKIT_ANTHROPIC_API_KEY` is not set on the project**, so the four-`ok` assertion has not
      run there. Set it and re-run; that is the only leg left.*

### 2. Social copy fails on live traffic — [issue #4](https://github.com/inertialabsxyz/promo-kit/issues/4)

The highest-severity functional defect, and the one the offline suite structurally cannot catch.
`SocialGenerator.generate` looped over platforms and `await`ed the provider **inside** the loop, so
a request was the *sum* of round trips. Instagram completions measured ~13s during the cassette
recording pass; the default platform list is `["instagram","x"]`, so the normal case was ~26s
against a then-20s per-asset budget (`config.py` `asset_timeout_seconds`, applied by
`orchestrator._run_generator`). The social slot therefore failed soft to `status:"error"` on real
traffic — correctly, per FR-9, for a non-existent problem. Every content-bearing test replays
cassettes, and cassette reads are instant, so CI was green throughout.

**A second defect of the same shape was found later, by the first live run of the Layer 2 evals.**
`social` and `email` parsed the model's reply with `json.loads`, but nothing *constrained* it — the
prompt asked for JSON and the parser hoped. Roughly **1 live generation in 30** came back
malformed (a playful caption carrying an unescaped quote is enough), and the parse failure failed
the whole asset soft, again for a problem the caller did not have. The offline suite is
structurally blind to it for exactly the reason above: **a cassette can only replay a reply that
already parsed.** Fixed by sending a JSON schema as `output_config` so the API constrains the
response rather than the prompt requesting it — no re-record was needed, since the cassette key
hashes `(model, temperature, system, user)` and none of those changed.

- [x] Fan the per-platform calls out with `asyncio.gather`, preserving platform ordering. Issue #4
      has the full brief, including the "do not raise the timeout, that masks it" constraint.
- [x] Add the concurrency test the issue specifies (provider double that sleeps and records start
      timestamps) — this is the regression guard that makes the class of bug visible.
      *`tests/unit/test_social.py` asserts the platform calls overlap.*
- [x] **#4 is necessary but not sufficient — pair it with the async brand-voice fix in blocker 4.**
      `resolve_brand_voice` was a **synchronous** `httpx.get` (5s timeout per URL) called on the
      *first line* of `SocialGenerator.generate` and again in `EmailGenerator.generate` — inside the
      per-asset timeout, on the event loop. With `brandVoiceExamples` containing URLs (the path the
      README's own example request shows), it stalled the loop for both generators *and* blocked
      poster and landing. *Both shipped together; `resolve_brand_voice` is now `async`.*
- [x] **Separately: measure the real end-to-end latency once, against the live provider, and
      record the number.** *Done — [`latency-baseline.md`](latency-baseline.md). The slowest single
      completion was 25.68s and social projects to a ~21s median even once concurrent, so the 20s
      budget was raised to **45s**, with `provider_max_retries` 1 and `provider_timeout_seconds` 35s
      sized to fit inside it. **Confirmed end to end** by blocker 1's smoke test through the built
      image: social `ok` at **19.3s** — comfortably inside 45s, and over the old 20s budget, which
      is the defect this blocker described, reproduced and then closed.*

### 3. Poster rendering launches a whole browser per request

`poster._render_html` opened `async_playwright()` and `chromium.launch()` on **every** render and
closed it in `finally`. That was a full browser cold start (~1–2s) per poster and several hundred MB
resident per *concurrent* request — with no pooling and no concurrency cap. Two simultaneous
`POST /promokit` calls meant two Chromium processes; ten meant ten, and the container OOMs before
the per-asset timeout fires.

- [x] Reuse one browser across requests (launch on app startup, close on shutdown) or bound
      concurrent renders with a semaphore. Either is fine; unbounded per-request launch is not.
      *Both: `promokit.browser` launches one Chromium in the app lifespan and `render_slot()` bounds
      concurrent renders to `max_concurrent_renders`. A browser that dies is replaced rather than
      handed out again, and a browser that will not launch does not stop the service starting.*
- [ ] Load-test the chosen shape at the concurrency the host will actually produce, and set the
      container memory limit from the measurement.
      *Needs a load test against a deployed instance. `MEMORY=1g` in the `Makefile` is still derived
      from architecture §9's ~300MB-per-render estimate, not measured — `deployment.md` flags the
      figure as provisional. This is the last unmeasured number in the deployment and it is the one
      that decides whether the container OOMs; do it on the first deployment.*
      *A first probe against the Vercel deployment: 4, 10 and 20 concurrent `POST /promokit`
      requests (no provider key, so poster and landing only) **all returned a 1080×1350 poster**,
      the slowest in 4.9s. That shows rendering survives concurrency there without `--ipc=host`.
      It is not the load test: memory was not measured, Vercel may have spread the requests over
      several instances, and the provider-backed assets were not exercised. The concurrency to
      test at is promo-tor's, which is not built.*
- [x] **Fix the remote-image race.** `page.set_content(..., wait_until="domcontentloaded")` does
      not wait for `event.imageUrl` to load, so the screenshot can be taken before the event image
      paints — a silently image-less poster. *The render now waits for the image to settle under a
      bounded timeout and drops it rather than the poster if it does not arrive; the test serves a
      real image from loopback and compares pixels against the no-image render.*
- [x] Bound the image fetch: a host-supplied `imageUrl` is fetched by the browser with no timeout,
      no size cap, and no scheme/host restriction. See blocker 4 — same class of problem.
      *All three: `brand_voice_fetch_timeout_seconds` bounds the wait, `poster_image_max_bytes`
      (8MB, sized for a real 1080×1350 hero) bounds the body, and the route guard applies
      `brandvoice`'s scheme/address policy to every hop — it walks redirects itself, because
      `continue_` would let the browser follow a vetted URL to an unvetted one.*

### 4. Untrusted input is not bounded at the boundary

[Architecture §10](promo-kit-architecture.md#10-security--compliance) requires input to be
"validated and length-bounded before prompting". Pydantic validated *shape* only — `EventIn` and
`Options` in `src/promokit/schemas.py` carried no bounds at all. The schemas are a frozen Phase-1
contract, so adding constraints was a deliberate contract change; the caps live in `Settings` and
are read once at import, and the defaults are in the README's Configuration section.

- [x] **Cap free-text length.** `title`, `description`, `venue`, `price`, `tweakHint` and each
      `brandVoiceExamples` entry are unbounded `str`. A megabyte description goes straight into the
      prompt at the caller's choosing and the service's cost. *Every cap sits above the golden set's
      maxima, so no golden event is truncated and no cassette key changes —
      `tests/unit/test_schemas.py` proves it against the frozen set.*
- [x] **Allowlist `platforms` and cap its length.** `Options.platforms` is a free-form
      `list[str]`, and `social.limit_for()` deliberately falls back to a *permissive* limit for
      unknown names. One request with 100 arbitrary platform strings is 100 LLM calls. This is the
      cheapest amplification vector in the service. *`SUPPORTED_PLATFORMS` is now an allowlist of
      exactly `instagram` and `x`, capped at `max_platforms`.*
- [x] **Cap `brandVoiceExamples` count** — each URL entry is a separate outbound fetch.
- [x] **Constrain brand-voice link fetching (SSRF).** `brandvoice._fetch_text` called
      `httpx.get(url, follow_redirects=True)` on a **caller-supplied URL** with no scheme check, no
      private-IP/loopback block, and no response size cap. *Now `http(s)` only, every resolved
      address required to be publicly routable, redirects followed manually so each hop is
      re-checked, body read under `brand_voice_max_bytes`, and an unreachable or rejected URL still
      skipped rather than fatal (FR-8). The same policy now guards `event.imageUrl`.*
- [x] **Make that fetch async.** *`resolve_brand_voice` is `async` and uses `httpx.AsyncClient`;
      name resolution runs on the loop's resolver.*
- [x] Set a request body size limit at the proxy/ASGI layer.
      *Needs the deploy platform. The value is chosen and written down — **1MB**, an order of
      magnitude over the largest well-formed request, derived in
      [`deployment.md`](deployment.md#request-body-size) — but only the proxy can enforce it. The
      Pydantic bounds above are the second line and are done.*
      *Closed by the platform, at a different value: Vercel caps a Function's request body at
      **4.5MB** and the figure is not configurable, so the 1MB chosen here cannot be enforced.
      Confirmed live — a 5MB body is refused with `413 FUNCTION_PAYLOAD_TOO_LARGE` before it
      reaches the service, and a 2MB body with a valid key gets a structured `400` from the
      Pydantic bounds. Bodies between 1MB and 4.5MB therefore reach the event loop; that is the
      accepted cost of the platform.*

### 5. Nothing is observable (NFR-4, NFR-5)

Both were declared and neither was implemented. `structlog` was a **declared dependency with zero
usages in `src/`**. `Completion` carried `input_tokens`/`output_tokens` "for cost accounting
(NFR-5)" and **nothing read them**. [Architecture §11](promo-kit-architecture.md#11-failure-handling)
requires all failures logged with a correlation id — none existed. In production that meant a
generator failing soft was completely invisible: the host got a `status:"error"` string and no one
else ever knew.

- [x] Structured logging via `structlog`: one line per request with a correlation id, and one per
      asset with name, outcome, and duration. Scrub event free-text per §10.
      *`src/promokit/observability.py`. Free-text keys are replaced by their character count in the
      processor chain, not by convention. An inbound `X-Request-ID` is adopted as the correlation id
      (bounded and charset-checked) so the host's trace spans both services.*
- [x] Log the fail-soft path explicitly. `orchestrator._run_generator` swallows every exception
      into `_error_asset` — that `except Exception` is the single most important place in the
      service to emit a log line, and it emits nothing. *It now logs at `warning` with the asset
      name, exception type and a bounded message, and distinguishes a timeout from an exception.*
- [x] Aggregate token usage per request and log it (NFR-5). The data is already on `Completion`;
      it just needs to be summed and surfaced. This also unblocks **EV-14** (per-asset latency,
      tokens, cost). *A `ContextVar` accumulator chains each asset's usage into the request total,
      so the `gather`-spawned child tasks still aggregate.*
- [ ] Alert on sustained `status:"error"` rate per asset and on `/health` failure. A quiet 100%
      social-error rate is exactly blocker 2's failure mode — it must page, not hide.
      *Needs the deploy platform's log/alerting stack. The **signal** exists and is the point of the
      work above: `event="asset"` lines carry `asset`, `status` and `correlation_id`, so the alert
      is a query over them. Nothing in this repo can page anyone.*
      *The platform is now Vercel and the lines land in its runtime logs. No alert is configured
      on them yet, so this is still open.*
- [x] Never log the provider key or the client API key (already `SecretStr`-masked in `Settings`;
      confirm nothing stringifies them once logging exists). *A redactor built from both keys
      rewrites any occurrence out of any log value, and an integration test asserts neither key nor
      the word `Bearer` reaches stdout on a real request.*

### 6. Provider-error retry is unconfigured (architecture §11)

§11 specifies "provider errors retried with backoff a small number of times within the asset's
timeout". There was no retry logic in `src/`. `AsyncAnthropic` retries twice by default, so the
behaviour was *partly* inherited — but unconfigured, undocumented, and unbounded against
`asset_timeout_seconds`, so a retried 429 could consume the whole budget and surface as
`generator timed out`.

- [x] Set `max_retries` explicitly on the client and confirm the retry window fits inside the
      per-asset timeout rather than exceeding it. *`provider_max_retries` (**1**, not the SDK's 2)
      and `provider_timeout_seconds` (**35s**) are passed to `AsyncAnthropic`. One retry plus one
      full completion is ~29s, inside the 45s budget; two full attempts would not fit any sane
      synchronous budget. The sizing is derived in [`latency-baseline.md`](latency-baseline.md).*
- [x] Confirm §11's total-outage case: an unreachable provider currently yields four
      `status:"error"` slots and a `200`, not the `502` §11 describes. Decide which behaviour is
      correct and make code and doc agree. *Decided: the `200` is the contract. FR-9 is the stronger
      requirement and a partial kit is more useful to the host than an error, so architecture §11
      was amended to match the code, and `tests/integration/test_observability_api.py` pins it so
      the `502` cannot be reintroduced by accident.*

### 7. No CI — the gates are honour-system

There was **no `.github/` directory**. `make check` and `make test-eval` are the repo's own
mandated pre-commit and pre-PR gates
([`.claude/rules/testing.md`](../.claude/rules/testing.md)) and neither had ever run anywhere but a
developer's laptop. [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) now runs both, pinned
to Python 3.12 — the container's interpreter, so CI and production agree.

- [x] Add a workflow running `make check` on every push and PR. *Precisely: every pull request and
      every push to `main`. Every change reaches `main` through a PR, so the pair covers all of
      them without running the gate twice on each push to a branch that already has one open.*
- [x] Add `make test-eval` on PRs touching `src/promokit/generators/**`, `providers/**`,
      `schemas.py`, or a prompt. It replays cassettes and runs fully offline (**186 passed, 1
      skipped**, ~21s, no network), so it is CI-safe. *The path filter also covers `templates/**`
      and `tests/eval/**`; prompts live inside the generator modules, so `generators/**` covers
      them. The job additionally asserts the cassettes and golden set are unchanged afterwards.*
- [x] Ensure `PROMOKIT_RECORD` is never set in CI — a recording pass makes live provider calls.
      *Pinned to empty at workflow level so no inherited environment can switch it on, **and**
      asserted in a step before any test runs — absence is not relied on.*
- [x] Fix the two test-infra defects that make the gate untrustworthy, both already written up:
      - [x] [#5](https://github.com/inertialabsxyz/promo-kit/issues/5) — `test_social_api.py`'s
            skip guard checked only the social cassette dir, but two of its three tests drive the
            full fan-out and need email cassettes too. *`conftest.cassettes_recorded()` now requires
            every LLM-backed asset's cassettes before the fan-out tests run.*
      - [x] [#6](https://github.com/inertialabsxyz/promo-kit/issues/6) — the social recording pass
            wrote the **email** generator's cassette into `cassettes/social/`. *`KitCassetteProvider`
            routes a recording to the subdir of the generator that issued it, resolved from a marker
            in the system prompt.*

Also added, because it is what CI is *for*: the image is built **and served** on every change, with
`/health`, the template path and the non-root user asserted against the running container (blocker
1 stays true rather than rotting).

### 8. Operational hardening

- [x] **Rate limiting.** None existed. A single authenticated caller could drive unbounded LLM spend
      and unbounded Chromium launches. Bound requests per key, at minimum at the proxy.
      *`src/promokit/ratelimit.py`: a per-key sliding 60-second window from
      `rate_limit_per_minute` (60), returning `429` with `Retry-After`. It is a dependency on both
      POST routes declared after auth, so it keys on an authenticated caller, and `GET /health`
      carries no such dependency. Counters are in process, so the bound is per instance — recorded
      in `deployment.md`, with a proxy-level limit recommended alongside it.*
      *On Vercel that proxy-level limit is what is missing: the counters reset on every cold start
      and are per instance, so the in-process bound is not a dependable spend bound there
      ([`deployment.md`](deployment.md#vercel--the-live-deployment)). The dependable one is a
      rate-limit rule in the Vercel Firewall on `/promokit*`, and **none is configured**.*
- [x] **API key management.** `PROMOKIT_API_KEY` is one static shared secret with no rotation path
      and no per-host key. Acceptable for one host; document the rotation procedure. Auth itself is
      correct — constant-time compare, fails closed with no key configured (`auth.py`), covered by
      integration tests. *The six-step rotation procedure, including the non-zero-downtime caveat
      and the rollback, is in [`deployment.md`](deployment.md#api-key-rotation).*
- [x] Confirm on the live host that every route except `GET /health` requires the key, and that
      `/docs` exposure is a deliberate decision.
      *Needs the live host. The decision is made and written down — `/docs`, `/redoc` and
      `/openapi.json` are schema-only and should be blocked at the proxy for anything
      internet-facing ([`deployment.md`](deployment.md#route-exposure)) — and the auth half is
      covered by integration tests. Confirmed **against the running container** during the blocker-1
      smoke test: `POST /promokit` without the header is `401`, `GET /health` without one is `200`.
      What is left is the same check against the deployed host behind its proxy; it rides with the
      smoke test in blocker 1.*
      *Confirmed against the Vercel deployment: `GET /health` is `200` without a key, `POST
      /promokit` and `POST /promokit/regenerate` are `401` without one, and `/docs`, `/redoc` and
      `/openapi.json` are `404` — `vercel.json` does not route them to the service, and
      `tests/unit/test_vercel_config.py` keeps it that way.*
- [ ] **Response size.** Every kit inlines the poster as a base64 `data:` URL — a ~1080×1350 PNG in
      JSON on every response. Measure it, confirm the host tolerates it, and check no proxy body
      limit sits below it. (Architecture §9 offers an object store as the alternative — deferred,
      see below.)
      *Measured twice from the built image: **511,360 bytes** with the stub provider, and
      **532,731 bytes** on the live-key smoke test (a 394,530-byte PNG at 1080×1350, plus real copy
      for the other three slots). Both are floors — neither event carried a hero image. The poster
      dominates and the model's copy moves the total by ~4%, so the **2MB** proxy ceiling
      `deployment.md` recommends holds with room to spare. The two halves that remain — confirming
      the *host* tolerates it, and that no proxy limit sits below it — need the deploy.*
      *The proxy half is closed: Vercel caps a Function's response body at 4.5MB, well above the
      kit. The host half is not: the host is promo-tor (D5), which is not built, so nothing has
      yet stored a kit. Unticked for that reason alone.*
- [x] Terminate TLS in front of the service and set sane proxy timeouts above the **~45s** worst
      case (`asset_timeout_seconds`, raised from 20s by the latency baseline).
      *Needs the deploy platform. The values are chosen: **60s** proxy read timeout, giving headroom
      over the 45s ceiling without letting a hung request hold a connection — a timeout at or below
      45s would cut the connection before the service's own fail-soft path could return the partial
      kit, turning a `200` with one error slot into a gateway error and defeating FR-9. TLS gates
      any run over a network; see [`deployment.md`](deployment.md#tls-termination--gates-any-run-over-a-network).*
      *Closed by the platform: Vercel terminates TLS on every deployment URL, and there is no
      proxy read timeout to set — the Function's maximum duration is the ceiling, 300s by default
      against the 45s worst case ([`deployment.md`](deployment.md#vercel--the-live-deployment)).
      The TLS half is confirmed live. The 300s is Vercel's documented default, not exercised: with
      no provider key set, the slowest request run there took 5.2s, so a 45s request surviving the
      platform rides with the blocker-1 smoke test.*
- [x] `.env` is correctly gitignored and untracked (verified) — confirm the deploy platform's
      secret store is used rather than a mounted `.env`. *`.env` is gitignored, untracked, and
      excluded by `.dockerignore`; `make docker-run` passes both keys through from the caller's
      environment and never mounts a file. Which platform store to use, and the instruction not to
      mount a `.env`, are in [`deployment.md`](deployment.md#secrets) — picking the store is a
      deploy-time action.*

---

## Sequencing — how the open issues gated the blockers

**All three issues (#4, #5, #6) are now closed** — see blockers 2 and 7. This section is kept as the
record of the dependency analysis that set the phase order; the re-record hazard it describes is
still live the next time anyone records cassettes.

All three issues were actionable against `main` (both gates passed), so **nothing in this
checklist blocked the issues**. The dependencies ran the other way.

| Issue | Blocks | Why |
|---|---|---|
| [#4](https://github.com/inertialabsxyz/promo-kit/issues/4) social concurrency | **Blocker 1**, final smoke test · **Blocker 5**, error-rate alert | The smoke test's pass condition is four `status:"ok"` slots against a live key. With #4 open, social returns `status:"error"` on real traffic, so the container item cannot be signed off. Likewise the alert can't be calibrated against a permanently-firing signal. |
| [#5](https://github.com/inertialabsxyz/promo-kit/issues/5) cassette skip guard · [#6](https://github.com/inertialabsxyz/promo-kit/issues/6) cassette routing | **Blocker 4**, input length caps | Neither blocks CI going green — cassettes are committed and both asset dirs are populated on `main`, so `make check` passes in CI today. What they block is **re-recording**. Cassette keys are a SHA-256 of `(model, temperature, system, user)`, so capping `description` truncates the long-copy golden events, changes the user prompt, and misses every affected cassette. That forced re-record is precisely the pass where #6 misfiles email cassettes into `social/` and #5's guard turns `make check` red mid-flight. |

Notes on ordering:

- **#5 and #6 are independent of each other.** Both branch off `main` and both edit
  `tests/integration/test_social_api.py`, but at non-adjacent regions (the skip guard at lines
  23–25 vs. the provider factory at 46–61), so they merge cleanly in either order.
- **#4 touches only `social.py`** and changes no prompt, so existing cassettes stay valid — it does
  not interact with #5 or #6.
- **Where they land on the critical path:** #4 is step 1. #5 and #6 gate only blocker 4's input
  caps, so they belong immediately **before step 3** — they are cheap and test-only, so pull them
  forward if convenient, but they are not a prerequisite for steps 0–2.

---

## Explicitly out of scope for the first live deployment

Deferred by design — do **not** pull forward without an explicit decision. Each records *why* and
the **trigger** that flips it into scope.

> **Scope sweep, end of the hardening run.** Every item below was checked against the merged code:
> no `202`/polling mode or job store, no object store/CDN or upload path (the poster is still an
> inline `data:` URL), no metrics endpoint or metrics client dependency, no Layer 2 evals
> (`tests/eval/` is EV-1…EV-8 only), no persistence, no publishing, no tenancy or billing, and still
> exactly one poster template at one size (`templates/poster/default.html`). Runtime dependencies
> are unchanged bar what the hardening required. **Nothing deferred was pulled forward**, and every
> trigger below is still recorded. The one place a deferred item was *considered* is rate limiting:
> a shared Redis store would make the per-key bound exact across instances, and it was deliberately
> not done — the limiter is in process and `deployment.md` records the consequence.

- **Job-based execution mode** (`202` + poll/webhook,
  [architecture §6](promo-kit-architecture.md#6-execution-model-sync-vs-job)). Synchronous is the
  documented v1 default and the host is expected to call promo-kit off its own critical path.
  *Trigger:* measured p95 latency (blocker 2) exceeds what the host's background job tolerates, or
  the host wants to show progress per asset. Note §6's own caveat — a job store reintroduces state
  and must stay ephemeral to preserve D1.
- **Object store / CDN for posters** (architecture §9). Inline `data:` URLs keep the service
  genuinely stateless, which is the whole point of D1. *Trigger:* measured response size breaks the
  host, or the host asks for a URL it can hotlink.
- **Prometheus / metrics endpoint.** Structured logs plus one alert (blocker 5) is the honest
  minimum for a single-host pilot; a metrics stack is the next increment, not the first.
  *Trigger:* more than one host, or a latency/cost trend that logs can't answer.
- **Layer 2 quality evals — EV-9 brand-voice fit** ([requirements
  §12](promo-kit-requirements.md#12-evaluation)). **The trigger fired and was acted on:** the first
  candidate prompt change after the hardening run (shortening social's Instagram brief, or
  splitting its per-cadence calls, to cut the ~24s social latency) is exactly the change §12 says
  must not ship blind. **EV-10 and EV-11 are now implemented** in `tests/quality/` — pairwise
  LLM-as-judge, `make test-quality`, billed by necessity: the judge reads a (baseline, candidate)
  pair no cassette contains, so that call cannot be replayed. Everything either side of it is
  offline — `make eval-baseline` replays the committed cassettes for free. **EV-9 remains
  deferred**, and not for engineering reasons: it scores output against the host's supplied example
  posts and the golden set has none — see the brand-voice corpus item under Adoption-stage.
  *Trigger:* the centre supplies its best posts; at that point EV-9 is a rubric away, the harness
  already exists.
- **Layer 3 production metrics — EV-12 minor-edit publish rate, EV-13 regeneration rate.** These
  require the *host* to report edit distance and regeneration counts back; promo-kit cannot observe
  them, being stateless. *Trigger:* the host's edit UI ships — EV-12 is §11's best proxy for real
  output quality and is worth asking for as part of that work.
- **Additional poster templates and sizes** (1080×1920 Stories, 1080×1080 square). FR-3 scopes v0
  to the 4:5 default; `templateId` selection already works, so this is content, not architecture.
  *Trigger:* the centre asks for Stories.
- **Persistence, publishing, analytics, multi-tenancy and billing** — permanently out per
  [requirements §3](promo-kit-requirements.md#3-scope) and D1. Not deferred; *excluded*. Pulling any
  of these in is a change to what promo-kit is.

---

## Adoption-stage (after the first events go out)

- **Brand-voice corpus.** D3 puts brand voice in few-shot examples supplied per request, and FR-8's
  link-fetching path exists — but no one has yet chosen the centre's best posts. Until real examples
  are wired into the host's calls, output is generically on-brand at best. Cheapest quality win
  available, and it needs the centre's judgement, not engineering. It now also **blocks EV-9**: the
  Layer 2 harness exists and EV-9 is a rubric away, but brand-voice fit cannot be scored against
  examples nobody has chosen. Scoring it against invented ones would measure fit to fiction.
- **Poster theming.** Templates expose colours/fonts/logo as CSS variables (D4) and ship with a
  neutral default. The centre has no existing brand template (§10 resolved Q5), so this is a design
  conversation to have once posters are landing in front of them.
- **The host's review/edit/approve UI.** Owned by the host side (promo-tor and efimera ticket) per D1/D5 — nothing in this repo
  delivers it. It is nonetheless the actual gate on the §11 success metric: four perfect drafts the
  staff cannot conveniently edit still cost hours. Worth confirming the host's plan for it before
  counting the integration as done.
- **`PROMOKIT_LANDING_POLISH`.** Off by default; the deterministic landing path always works and
  the polish degrades back to it. Turn it on deliberately, after a Layer 2 eval shows it actually
  improves the copy. Layer 2 now exists but does **not** cover this: EV-10 judges only the
  LLM-authored social and email assets, and landing is deterministic assembly unless this flag is
  set, so there is nothing for a rubric to compare until it is. Judging the polished landing body
  against the deterministic one is the eval this bullet is waiting on.
