# promo-kit — Production Checklist

**Scope:** This checklist gives the conditions that must be true before promo-kit can operate as a
**live plugin against the culture centre's ticket system**. In that mode, it makes real assets for
real events. This checklist does *not* use the multi-tenant SaaS standard. This is a decision. It
has no billing, no accounts, no job queue and no object store. Those items are §3 out-of-scope or
Phase-2 concerns.

**Caller, as agreed later:** We wrote this checklist with the ticket system as the direct caller of
promo-kit. In the agreed deployment, the caller is promo-tor. efimera ticket asks promo-tor to
promote an event ([requirements D5](promo-kit-requirements.md#4-key-decisions)). If this document
says that the ticket system calls promo-kit or integrates with promo-kit, read "the host".

**Status after the production hardening run:** All six delivery phases
([architecture §13](promo-kit-architecture.md#13-phased-delivery)) are merged. The hardening phases
below are also merged. `make check` → **258 passed**. `make test-eval` → **186 passed, 1 skipped**.
Both gates now run in CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) on Python 3.12,
which is the interpreter of the container. Before, the gates ran only on a laptop.

The original gap is closed. These items are now true:

- There **is** a container (`Dockerfile`, [`deployment.md`](deployment.md)).
- There **are** structured log lines with a correlation id and token totals.
- The flagship social asset returns inside its budget. This is measured
  ([`latency-baseline.md`](latency-baseline.md)).
- Untrusted input is bounded at the boundary.
- The service starts the browser one time, not one time for each request.

**It has now run outside a test process.** We used a live key to operate the built image. The
results were:

- `200` in 19.3s.
- All four slots `ok`.
- The poster decoded to 1080×1350.
- The response was 532,731 bytes.
- The peak memory was 206MiB.

That run also found the one defect that no offline test was able to find. The email template resolved
through a repo-layout path. That path does not exist inside the image. As a result, every email
failed soft in the container, but the suite stayed green. The defect is fixed, it has a regression
test, and CI probes it.

**It is now deployed.** promo-kit runs on Vercel as a container-image Function. It is in the same
team as efimera ticket ([`deployment.md`](deployment.md#vercel--the-live-deployment)). The
deployment closed these items:

- TLS.
- The live auth and route-exposure check.
- The proxy limits.

The notes on the unticked items tell what the deployment settled and what it did not settle.

**It was not possible to close the open items from a checkout. The deployment did not close them
either.** Each unticked item below has a note. The note tells what the item still needs. An honest
list of open items is more valuable than a document with all items ticked.

| Left to do | Blocker | Needs |
|---|---|---|
| Do the live smoke test again **over HTTPS** with a provider key. On the container, it was done over HTTP, and all four slots were `ok`. On Vercel, it was done over HTTPS without a key, and poster and landing were `ok`. | 1 | `PROMOKIT_ANTHROPIC_API_KEY` set on the Vercel project ([command](deployment.md#the-live-key-smoke-test--run-this-by-hand)) |
| Do a load test at real concurrency and measure peak memory | 3 | The real concurrency of promo-tor, which is not built. A memory measurement on the deployed instance. |
| Size the instance for Chromium | 1 | The load test above |
| Make sure that the host accepts a response of about 500KB | 8 | The host. The host is promo-tor, which is not built. |
| Set an alert on a continuous per-asset `status:"error"` and on `/health` failure | 5 | An alert over the Vercel runtime logs. None is configured. The log signal exists. |
| Set a rate-limit rule in the Vercel Firewall on `/promokit*` | 8 | The configuration of the rule. The in-process limit is not a dependable spend bound on Vercel. |

The deployment closed these items, so they are not in the table:

- The route-exposure and `/docs` check on the live host (blocker 8).
- TLS termination and the proxy timeout (blocker 8).
- The request body limit at the proxy (blocker 4). The platform sets this limit at a fixed 4.5MB,
  not at the 1MB that we chose here.

---

## Critical path — the go/no-go order

The eight blockers are not equal gates for the pilot. For a single supervised event against the
ticket system of the culture centre, do them in this order. Steps 0–3 gate a first watched run. The
hardening tail below gates *real* traffic. There is one exception, and the text there gives it.

**Steps 0–3 and all of the hardening tail are complete in the repo.** We keep the text below as the
record of *why* we put them in that order. We also keep it because the two items that still gate
the pilot are in it: the live smoke test and TLS. *After that, the Vercel deployment closed TLS.
The smoke test waits only for the provider key on Vercel.*

0. ✅ **Measure real end-to-end latency, once, against the live provider** (blocker 2, final bullet).
   All content tests replay cassettes. As a result, *no latency number in this repo was real*. This
   one measurement gated three things:
   - the per-asset budget for **all four** generators
   - the retry window (blocker 6)
   - the sync-vs-job deferral.

   We did it before any timeout-sensitive fix. It showed that the budget was wrong. See
   [`latency-baseline.md`](latency-baseline.md). The original 20s failed every sampled live
   request. As a result, `asset_timeout_seconds` is now **45.0**. This change **superseded the "Do
   Not Touch: `config.py`" constraint of issue #4**, as this document expected. Every budget figure
   in this document is 45s, not 20s.
1. ✅ **Make the flagship asset return** (blocker 2, issue #4). **The async brand-voice fix of
   blocker 4 shipped with it.** Social failed soft to `status:"error"` on every live request. Each
   request took about 26s, and the budget at that time was 20s. The sync `httpx.get` in
   `resolve_brand_voice` ran on the event loop inside the same budget. Thus a `gather()` of only the
   platform calls was not sufficient to prove the budget. Both fixes landed together. The smoke test of blocker 1
   is now unblocked, and it needs only a live key.
2. ✅ **Ship a deployable artifact** (blocker 1). The artifact has these parts:
   - `Dockerfile`
   - `.dockerignore`
   - `make docker-build`/`docker-run`
   - [`deployment.md`](deployment.md).

   CI builds and serves the image on each change.
3. ✅ **Close the two resource-exhaustion paths**: blocker 3 (browser-per-request) and blocker 4
   (unbounded input · SSRF). We decided the concurrency and memory model one time:
   - `gather()` for the social calls
   - one browser, started at startup
   - `max_concurrent_renders` to bound renders
   - `rate_limit_per_minute` to ask the same question at the edge.

   The number that comes from this model is *not* verified. See the load test of blocker 3.

**Then, in parallel, do the hardening tail.** A supervised run is its own observability. Thus these
items gate *real* traffic, not a first watched run. **The exception is TLS termination in blocker
8, which gates any run over a network.** Without TLS, the API key crosses the network in plaintext.
The hardening tail has four blockers:

- Blocker 5 (observability). With it, a silent 100% error rate *pages* a person and does not stay
  hidden. This item has the highest value here.
- Blocker 6 (retry window).
- Blocker 7 (CI).
- Blocker 8 (rate limits, key rotation, TLS).

All four are implemented. Some parts need the deploy platform: alerts, TLS, proxy limits and the
secret store. The notes in each item identify these parts.

The **Sequencing** section below gives the issue-level order (#4 / #5 / #6).

---

## Who our persona is

**The staff of the culture centre, through their ticket system.** They are a small team with little
time and few people. They use a custom Node/JS ticket system that they own. Their problem is not
tickets. Their problem is PR and marketing. For each event, they must make a social post, a poster,
a web page and an email by hand from the start
([requirements §1](promo-kit-requirements.md#1-background)).

- **What they get:** Four editable drafts for each event. promo-kit makes them from the title and
  description that the staff already type. A human reviews and approves the drafts. promo-kit never
  publishes them automatically (D2).
- **Decisive moment:** *"an event went out across all four channels and I only spent 15 minutes
  editing"*. This is the §11 success metric. Their journey puts the **drafts in their own edit UI**
  first. It does not put the API, the model or the prompt first.
- **Who actually integrates:** The host is the client, not a person. In the agreed deployment, the
  host is promo-tor, not the ticket system (requirements D5). promo-tor calls `POST /promokit` off
  its own request path and stores the JSON. It collects the edits and approval of the staff through
  efimera ticket. promo-kit is a plugin that is not coupled to the database or code of the host (D1,
  NFR-1).
- **What they need that the test suite does not cover:** They need three things:
  - a deployable artifact
  - social copy that returns on live traffic and does not time out
  - sufficient logs, so that a person other than the one who watched by chance notices a failed
    asset.

Sources: [`docs/promo-kit-requirements.md`](promo-kit-requirements.md) §1, §6, §11 ·
[`docs/promo-kit-architecture.md`](promo-kit-architecture.md) §9, §10, §11.

---

## Blockers — must complete before the service faces a real host

### 1. There is no deployable artifact (NFR-8)

NFR-8 and [architecture §8/§9](promo-kit-architecture.md#9-deployment) both specify a single
containerised Python service. This service bundles the Playwright Chromium runtime. There is now a
`Dockerfile` and a [`deployment.md`](deployment.md). `uv run uvicorn` from a checkout is the
development path. It is not the deployment path.

- [x] Add a `Dockerfile` on a Playwright Python base image, for example
      `mcr.microsoft.com/playwright/python`. Then Chromium and its system libs ship with the image.
      The `playwright install chromium` step of `make install` must be part of the image build. It
      must not run at boot.
      *Built on `mcr.microsoft.com/playwright/python:v1.61.0-noble`. This agrees with the pinned
      `playwright` version. `playwright install chromium` runs at build time.*
- [x] Pin the Python version. `pyproject.toml` declares `requires-python = ">=3.11"` and mypy
      targets `3.11`. But the local `.venv` is **3.14**. Thus the gate never ran on the version that
      the container will use. Select one version. Pin it in the image. Run `make check` on it.
      *3.12, which is the interpreter of the base image. `UV_PYTHON_DOWNLOADS=never` keeps uv on
      it. The gate is green on 3.12, and CI pins the same version.*
- [x] Verify that `templates/` ships inside the image and resolves.
      `poster._template_dir()` uses `Settings.poster_template_dir` if it exists. If not, it falls
      back to `Path(__file__).parents[3] / "templates" / "poster"`. That is a **repo-layout** path,
      and it will not exist under a site-packages install. Set `PROMOKIT_POSTER_TEMPLATE_DIR`
      explicitly in the image. Make sure that `available_templates()` is not empty at runtime, not
      only in tests.
      *Set to `/app/templates/poster`. `available_templates()` returns `{'default'}` in the
      container at runtime, and CI asserts it on every build.*
      ***The same defect was live in `email.py`, but this item did not name it.** `email.py` had no
      configured path. It had only the repo-layout constant. As a result, the email slot failed
      soft on **every** request inside the image
      (`/app/.venv/lib/python3.12/templates/email/default.html`). Only the live smoke test below
      found it. The offline suite runs from a checkout, where the fallback resolves by accident.*
      *The integration phase fixed it with four changes:*
      - *`email_template_dir` in config.*
      - *`PROMOKIT_EMAIL_TEMPLATE_DIR` in the image.*
      - *A regression test over both generators.*
      - *A CI probe of each in the image.*
- [x] Run as a non-root user. Chromium under root in a container is an unnecessary privilege.
      *`USER pwuser`. `id -u` is `1001` in the container at runtime, and CI asserts it.*
- [x] Connect a container healthcheck to `GET /health`. This route is already unauthenticated, and
      it already returns `{"status":"ok"}`. Use it for readiness and liveness on the platform.
      *`HEALTHCHECK` in the `Dockerfile`. `deployment.md` gives guidance for the platform probe.*
- [ ] Size the instance for Chromium. Architecture §9 budgets about 300MB for the runtime. See
      blocker 3: the actual peak is per concurrent request, not per container.
      *This item still needs a load test, but it is no longer unmeasured. The live smoke test below
      had a peak of **206MiB of the 1GiB limit (20%)** at concurrency 1. The §9 estimate is about
      300MB. Thus `MEMORY=1g` looks correct for a single supervised event. It is not yet justified
      for concurrent traffic. That is the load-test item of blocker 3, and this item still depends
      on it.*
      *On Vercel, the instance size is also not settled. The Vercel docs give the Standard instance
      as **2GB / 1 vCPU**. But Vercel reports this deployment as a **1GB** container service. It is
      not confirmed which figure is the memory limit of the Function at runtime. Peak memory on
      Vercel is still not measured. Thus this item stays open with the load test.*
- [ ] Do a smoke test of the built image end to end. Make sure that `POST /promokit` with a real
      key over HTTPS returns four `status:"ok"` slots. Make sure that the poster `data:` URL decodes
      to a 1080×1350 PNG.
      *We ran it against the built image with a live key. **All four slots were `ok`**, and the
      poster decoded to **(1080, 1350)**. The PNG was 394,530 bytes. There were six social entries:
      three cadences × two platforms. The response was `200` in **19.3s**, and it was 532,731
      bytes. On the same container, we confirmed `401` without the header and `/health` `200`
      without one.*
      ***It found a real defect**: the email template path above. That is why automation cannot
      replace this item.*
      ***It is unticked for one reason: it ran over plain HTTP against `localhost`, not HTTPS
      against a deployed host.** The reason is that TLS termination is the open item of blocker 8,
      and there is no deploy target yet. Do the test again as written in
      [`deployment.md`](deployment.md#the-live-key-smoke-test--run-this-by-hand) after TLS is in
      front of a real instance. That is the only leg left.
      `tests/integration/test_production_contract.py` asserts offline all that does not need the
      key.*
      *We did the test again over HTTPS against the Vercel deployment **without a provider key**.
      The result was `200`. `poster` was `ok` and decoded to **(1080, 1350)**, and `landing` was
      `ok`. `social` and `email` failed soft to `status:"error"`, as FR-9 specifies.*
      ***It is still unticked for one reason: `PROMOKIT_ANTHROPIC_API_KEY` is not set on the
      project.** As a result, the four-`ok` assertion did not run there. Set the key and do the test
      again. That is the only leg left.*

### 2. Social copy fails on live traffic — [issue #4](https://github.com/inertialabsxyz/promo-kit/issues/4)

This is the functional defect with the highest severity. The offline suite cannot catch it because
of its structure. `SocialGenerator.generate` looped over the platforms and `await`ed the provider
**inside** the loop. Thus the duration of a request was the *sum* of the round trips. Instagram
completions took about 13s in the cassette record pass. The default platform list is
`["instagram","x"]`.

Thus the normal case was about 26s. The per-asset budget at that time was 20s. That budget is
`asset_timeout_seconds` in `config.py`, and `orchestrator._run_generator` applies it. As a result,
the social slot failed soft to `status:"error"` on real traffic. This fail-soft result was correct
per FR-9, but the caller had no real problem. All content tests replay cassettes, and cassette reads
are instant, so CI was green all the time.

**Later, the first live run of the Layer 2 evals found a second defect of the same shape.** `social`
and `email` parsed the reply of the model with `json.loads`, but nothing *constrained* the reply.
The prompt asked for JSON, and the parser hoped for JSON. About **1 live generation in 30** came back
malformed. For example, a playful caption with an unescaped quote is sufficient to cause this. The
parse failure made the whole asset fail soft, and again the caller did not have the problem.

The offline suite cannot see this defect, for the same reason as above: **a cassette can only
replay a reply that already parsed.** The fix sends a JSON schema as `output_config`. Thus the API
constrains the response, and the prompt does not only request it. No re-record was necessary. The
cassette key hashes `(model, temperature, system, user)`, and none of those changed.

- [x] Use `asyncio.gather` to send the per-platform calls concurrently. Keep the platform order.
      Issue #4 has the full brief. The brief includes the "do not raise the timeout, that masks it"
      constraint.
- [x] Add the concurrency test that the issue specifies. The test uses a provider double that
      sleeps and records start timestamps. This test is the regression guard that makes this class
      of bug visible.
      *`tests/unit/test_social.py` asserts that the platform calls overlap.*
- [x] **#4 is necessary but not sufficient. Pair it with the async brand-voice fix in blocker 4.**
      `resolve_brand_voice` was a **synchronous** `httpx.get` with a 5s timeout for each URL.
      `SocialGenerator.generate` called it on its *first line*, and `EmailGenerator.generate` called
      it again. Both calls were inside the per-asset timeout, on the event loop. Some requests have
      URLs in `brandVoiceExamples`, and the example request in the README shows this path. For such
      requests, the call stopped the loop for both generators. It *also* blocked poster and
      landing. *Both fixes shipped together. `resolve_brand_voice` is now `async`.*
- [x] **Separately, measure the real end-to-end latency one time against the live provider. Record
      the number.** *Done. See [`latency-baseline.md`](latency-baseline.md). The slowest single
      completion was 25.68s. Social projects to a median of about 21s, also when concurrent. Thus
      the 20s budget was raised to **45s**. `provider_max_retries` is 1 and
      `provider_timeout_seconds` is 35s, and these values are sized to fit inside the budget.*
      *The smoke test of blocker 1 through the built image **confirmed this end to end**: social
      was `ok` at **19.3s**. This is well inside 45s. It is also over the old 20s budget, which is
      the defect that this blocker described. Thus the defect was reproduced and then closed.*

### 3. Poster rendering launches a whole browser per request

`poster._render_html` opened `async_playwright()` and `chromium.launch()` on **every** render. It
closed the browser in `finally`. Thus each poster had a full browser cold start of about 1–2s. Each
*concurrent* request also had several hundred MB resident. There was no browser pool and no
concurrency cap. Two simultaneous `POST /promokit` calls meant two Chromium processes.

Ten calls meant ten processes. Then the container gets an OOM before the per-asset timeout fires.

- [x] Use one browser for all requests. Start it at app startup and close it at shutdown. Or,
      bound concurrent renders with a semaphore. Either is acceptable. A new browser for each
      request with no bound is not acceptable.
      *Both are done. `promokit.browser` starts one Chromium in the app lifespan. `render_slot()`
      bounds concurrent renders to `max_concurrent_renders`. If a browser dies, the service replaces
      it and does not give it out again. If a browser does not start, the service still starts.*
- [ ] Do a load test of the selected shape at the concurrency that the host will actually produce.
      Set the container memory limit from the measurement.
      *This item needs a load test against a deployed instance. `MEMORY=1g` in the `Makefile`
      still comes from the estimate in architecture §9 of about 300MB for each render. It is not
      measured, and `deployment.md` identifies the figure as provisional. This is the last
      unmeasured number in the deployment. It is the number that decides if the container gets an
      OOM. Do it on the first deployment.*
      *A first probe ran against the Vercel deployment with 4, 10 and 20 concurrent
      `POST /promokit` requests. There was no provider key, so only poster and landing ran. **All
      requests returned a 1080×1350 poster**, and the slowest took 4.9s. This shows that the render
      step survives concurrency there without `--ipc=host`.*
      *It is not the load test. Memory was not measured. Vercel possibly spread the requests over
      several instances. The provider-backed assets were not exercised. The test must use the
      concurrency of promo-tor, which is not built.*
- [x] **Fix the remote-image race.** `page.set_content(..., wait_until="domcontentloaded")` does
      not wait for `event.imageUrl` to load. Thus the screenshot can occur before the event image
      paints. The result is a poster with no image and no error. *The render now waits for the
      image to settle under a bounded timeout. If the image does not arrive, the render drops the
      image, not the poster. The test serves a real image from loopback and compares pixels against
      the render with no image.*
- [x] Bound the image fetch. The browser fetches a host-supplied `imageUrl` with no timeout, no
      size cap and no scheme/host restriction. See blocker 4, which has the same class of problem.
      *All three are done. `brand_voice_fetch_timeout_seconds` bounds the wait.
      `poster_image_max_bytes` (8MB) bounds the body. This size is correct for a real 1080×1350
      hero image. The route guard applies the scheme/address policy of `brandvoice` to every hop.
      The guard follows redirects itself, because `continue_` lets the browser follow a vetted URL
      to an unvetted one.*

### 4. Untrusted input is not bounded at the boundary

[Architecture §10](promo-kit-architecture.md#10-security--compliance) requires that input is
"validated and length-bounded before prompting". Pydantic validated only the *shape*. `EventIn` and
`Options` in `src/promokit/schemas.py` had no bounds. The schemas are a frozen Phase-1 contract.
Thus the new constraints were an intentional contract change. The caps are in `Settings`, the
service reads them one time at import, and the Configuration section of the README gives the
defaults.

- [x] **Cap free-text length.** `title`, `description`, `venue`, `price`, `tweakHint` and each
      `brandVoiceExamples` entry are unbounded `str`. The caller can send a description of a
      megabyte directly into the prompt, and the service pays the cost. *Every cap is above the
      maxima of the golden set. Thus no golden event is truncated, and no cassette key changes.
      `tests/unit/test_schemas.py` proves this against the frozen set.*
- [x] **Allowlist `platforms` and cap its length.** `Options.platforms` is a free-form
      `list[str]`. For unknown names, `social.limit_for()` intentionally falls back to a
      *permissive* limit. One request with 100 arbitrary platform strings is 100 LLM calls. This is
      the cheapest amplification vector in the service. *`SUPPORTED_PLATFORMS` is now an allowlist
      of exactly `instagram` and `x`, with a cap of `max_platforms`.*
- [x] **Cap `brandVoiceExamples` count.** Each URL entry is a separate outbound fetch.
- [x] **Constrain brand-voice link fetching (SSRF).** `brandvoice._fetch_text` called
      `httpx.get(url, follow_redirects=True)` on a **caller-supplied URL**. It had no scheme check,
      no private-IP/loopback block and no response size cap. *Now the fetch has these controls:*
      - *Only `http(s)` is permitted.*
      - *Every resolved address must be publicly routable.*
      - *The code follows redirects manually, so it checks each hop again.*
      - *The code reads the body under `brand_voice_max_bytes`.*
      - *An unreachable or rejected URL is still skipped, and it is not fatal (FR-8).*

      *The same policy now guards `event.imageUrl`.*
- [x] **Make that fetch async.** *`resolve_brand_voice` is `async` and uses `httpx.AsyncClient`.
      Name resolution runs on the resolver of the loop.*
- [x] Set a request body size limit at the proxy/ASGI layer.
      *This needs the deploy platform. The value is selected and written down: **1MB**. This is
      about ten times the largest well-formed request, and
      [`deployment.md`](deployment.md#request-body-size) gives the derivation. But only the proxy
      can enforce it. The Pydantic bounds above are the second line of defence, and they are done.*
      *The platform closed this item, at a different value. Vercel caps the request body of a
      Function at **4.5MB**, and this figure is not configurable. Thus the 1MB value chosen here
      cannot be enforced. This is confirmed live. Vercel refuses a 5MB body with
      `413 FUNCTION_PAYLOAD_TOO_LARGE` before it gets to the service. A 2MB body with a valid key
      gets a structured `400` from the Pydantic bounds.*
      *Thus bodies between 1MB and 4.5MB get to the event loop. That is the accepted cost of the
      platform.*

### 5. Nothing is observable (NFR-4, NFR-5)

Both requirements were declared, and neither was implemented. `structlog` was a **declared
dependency with zero usages in `src/`**. `Completion` carried `input_tokens`/`output_tokens` "for
cost accounting (NFR-5)", and **nothing read them**.
[Architecture §11](promo-kit-architecture.md#11-failure-handling) requires that all failures are
logged with a correlation id. No correlation id existed. Thus, in production, a generator that
failed soft was fully invisible.

The host got a `status:"error"` string, and no other person or system knew about it.

- [x] Add structured logs with `structlog`. Log one line for each request with a correlation id.
      Log one line for each asset with name, outcome and duration. Scrub event free-text per §10.
      *`src/promokit/observability.py`. The processor chain replaces free-text keys with their
      character count. This is done in code, not by convention. The service adopts an inbound
      `X-Request-ID` as the correlation id, after it checks the length and the charset. Thus the
      trace of the host spans both services.*
- [x] Log the fail-soft path explicitly. `orchestrator._run_generator` catches every exception
      into `_error_asset`. That `except Exception` is the most important place in the service for a
      log line, and it emits nothing. *It now logs at `warning` with the asset name, the exception
      type and a bounded message. It also makes a distinction between a timeout and an exception.*
- [x] Aggregate token usage for each request and log it (NFR-5). The data is already on
      `Completion`. It needs only a sum and a log line. This also unblocks **EV-14** (per-asset
      latency, tokens, cost). *A `ContextVar` accumulator adds the usage of each asset into the
      request total. Thus the child tasks that `gather` starts still aggregate.*
- [ ] Set an alert on a continuous `status:"error"` rate for each asset and on `/health` failure.
      A quiet 100% social-error rate is exactly the failure mode of blocker 2. It must page a
      person. It must not stay hidden.
      *This needs the log and alert stack of the deploy platform. The **signal** exists, and it is
      the purpose of the work above. `event="asset"` lines carry `asset`, `status` and
      `correlation_id`. Thus the alert is a query over them. Nothing in this repo can page a
      person.*
      *The platform is now Vercel, and the lines go to its runtime logs. No alert is configured on
      them yet. Thus this item is still open.*
- [x] Never log the provider key or the client API key. `Settings` already masks them as
      `SecretStr`. Make sure that no code converts them to strings now that logs exist. *A
      redactor, built from both keys, removes each occurrence of a key from all log values. An
      integration test asserts that neither key nor the word `Bearer` gets to stdout on a real
      request.*

### 6. Provider-error retry is unconfigured (architecture §11)

§11 specifies "provider errors retried with backoff a small number of times within the asset's
timeout". There was no retry logic in `src/`. By default, `AsyncAnthropic` retries two times. Thus
the service *partly* inherited the behaviour. But the behaviour was not configured, not documented
and not bounded against `asset_timeout_seconds`. As a result, a retried 429 was able to use all of
the budget and show as `generator timed out`.

- [x] Set `max_retries` explicitly on the client. Make sure that the retry window fits inside the
      per-asset timeout and does not exceed it. *The service passes `provider_max_retries` and
      `provider_timeout_seconds` to `AsyncAnthropic`. `provider_max_retries` is **1**, not the SDK
      default of 2. `provider_timeout_seconds` is **35s**. One retry plus one full completion is
      about 29s, which is inside the 45s budget. Two full attempts do not fit any acceptable
      synchronous budget. [`latency-baseline.md`](latency-baseline.md) gives the derivation of these
      sizes.*
- [x] Confirm the total-outage case of §11. At this time, an unreachable provider gives four
      `status:"error"` slots and a `200`. §11 describes a `502`. Decide which behaviour is correct.
      Make the code and the doc agree. *Decision: the `200` is the contract. FR-9 is the stronger
      requirement, and a partial kit is more useful to the host than an error. Thus architecture §11
      was changed to agree with the code. `tests/integration/test_observability_api.py` pins this
      behaviour, so nobody can add the `502` again by accident.*

### 7. No CI — the gates are honour-system

There was **no `.github/` directory**. `make check` and `make test-eval` are the mandatory
pre-commit and pre-PR gates of this repo ([`.claude/rules/testing.md`](../.claude/rules/testing.md)).
Neither gate had ever run on a system other than a developer laptop. Now
[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs both. It pins them to Python 3.12,
which is the interpreter of the container. Thus CI and production agree.

- [x] Add a workflow that runs `make check` on every push and PR. *Exactly: on every pull request
      and on every push to `main`. Every change gets to `main` through a PR. Thus this pair covers
      all changes. The gate does not run two times on each push to a branch that already has an
      open PR.*
- [x] Add `make test-eval` on PRs that touch `src/promokit/generators/**`, `providers/**`,
      `schemas.py` or a prompt. It replays cassettes and runs fully offline (**186 passed, 1
      skipped**, about 21s, no network). Thus it is safe for CI. *The path filter also covers
      `templates/**` and `tests/eval/**`. Prompts are inside the generator modules, so
      `generators/**` covers them. The job also asserts that the cassettes and the golden set are
      unchanged after the run.*
- [x] Make sure that `PROMOKIT_RECORD` is never set in CI. A record pass makes live provider calls.
      *It is pinned to empty at workflow level, so no inherited environment can set it. **Also**, a
      step asserts it before any test runs. The workflow does not rely on its absence.*
- [x] Fix the two test-infra defects that make the gate untrustworthy. Both defects already have a
      write-up.
      - [x] [#5](https://github.com/inertialabsxyz/promo-kit/issues/5): The skip guard in
            `test_social_api.py` checked only the social cassette dir. But two of its three tests
            use the full fan-out, and they need email cassettes too.
            *`conftest.cassettes_recorded()` now requires the cassettes of every LLM-backed asset
            before the fan-out tests run.*
      - [x] [#6](https://github.com/inertialabsxyz/promo-kit/issues/6): The social record pass
            wrote the cassette of the **email** generator into `cassettes/social/`.
            *`KitCassetteProvider` sends a recorded cassette to the subdir of the generator that
            issued it. It finds that generator from a marker in the system prompt.*

We also added one more check, because this is the purpose *of* CI. On every change, CI builds **and
serves** the image. It asserts `/health`, the template path and the non-root user against the
container at runtime. Thus blocker 1 stays true and does not decay.

### 8. Operational hardening

- [x] **Rate limiting.** No rate limit existed. A single authenticated caller was able to cause
      unbounded LLM spend and unbounded Chromium launches. Bound the requests for each key, at
      minimum at the proxy.
      *`src/promokit/ratelimit.py` uses a sliding 60-second window for each key, from
      `rate_limit_per_minute` (60). It returns `429` with `Retry-After`. It is a dependency on both
      POST routes, declared after auth, so it keys on an authenticated caller. `GET /health` has no
      such dependency. The counters are in process, so the bound is per instance. `deployment.md`
      records this and recommends a proxy-level limit with it.*
      *On Vercel, that proxy-level limit is the part that is not there. The counters reset on every
      cold start and are per instance. Thus the in-process bound is not a dependable spend bound
      there ([`deployment.md`](deployment.md#vercel--the-live-deployment)). The dependable bound is
      a rate-limit rule in the Vercel Firewall on `/promokit*`, and **none is configured**.*
- [x] **API key management.** `PROMOKIT_API_KEY` is one static shared secret. It has no rotation
      path and no per-host key. This is acceptable for one host. Document the rotation procedure.
      Auth itself is correct: it uses a constant-time compare, and it fails closed if no key is
      configured (`auth.py`). Integration tests cover it. *The six-step rotation procedure is in
      [`deployment.md`](deployment.md#api-key-rotation). It includes the non-zero-downtime caveat
      and the rollback.*
- [x] Make sure on the live host that every route except `GET /health` requires the key. Make
      sure that the `/docs` exposure is an intentional decision.
      *This needs the live host. The decision is made and written down. `/docs`, `/redoc` and
      `/openapi.json` are schema-only. We recommend that the proxy blocks them for all use on the
      public internet ([`deployment.md`](deployment.md#route-exposure)). Integration tests cover the auth half.*
      *The blocker-1 smoke test confirmed it **against the container at runtime**:
      `POST /promokit` without the header is `401`, and `GET /health` without one is `200`. The
      same check against the deployed host behind its proxy is still to do. It goes with the smoke
      test in blocker 1.*
      *This is confirmed against the Vercel deployment. `GET /health` is `200` without a key.
      `POST /promokit` and `POST /promokit/regenerate` are `401` without one. `/docs`, `/redoc`
      and `/openapi.json` are `404`, because `vercel.json` does not route them to the service.
      `tests/unit/test_vercel_config.py` keeps it that way.*
- [ ] **Response size.** Every kit has the poster inline as a base64 `data:` URL. Thus every
      response has a PNG of about 1080×1350 in JSON. Measure it. Make sure that the host accepts
      it. Make sure that no proxy body limit is below it. Architecture §9 gives an object store as
      the alternative, but that is deferred (see below).
      *We measured it two times from the built image. With the stub provider, it was **511,360
      bytes**. On the live-key smoke test, it was **532,731 bytes**: a 394,530-byte PNG at
      1080×1350, plus real copy for the other three slots. Both values are minimums, because
      neither event had a hero image. The poster is the largest part, and the copy of the model
      changes the total by about 4%. Thus the **2MB** proxy ceiling that `deployment.md` recommends
      is sufficient, with much margin.*
      *Two halves remain. The first is to make sure that the *host* accepts it. The second is to
      make sure that no proxy limit is below it. Both need the deploy.*
      *The proxy half is closed. Vercel caps the response body of a Function at 4.5MB, which is
      much more than the kit. The host half is not closed. The host is promo-tor (D5), which is not
      built, so nothing has stored a kit yet. That is the only reason why this item is unticked.*
- [x] Terminate TLS in front of the service. Set correct proxy timeouts above the **about 45s**
      worst case. This worst case is `asset_timeout_seconds`, which the latency baseline raised
      from 20s.
      *This needs the deploy platform. The values are selected: a proxy read timeout of **60s**.
      This gives margin over the 45s ceiling, but it does not let a hung request hold a
      connection. A timeout at or below 45s cuts the connection before the fail-soft path of the
      service can return the partial kit. That changes a `200` with one error slot into a gateway
      error and defeats FR-9.*
      *TLS gates any run over a network. See
      [`deployment.md`](deployment.md#tls-termination--gates-any-run-over-a-network).*
      *The platform closed this item. Vercel terminates TLS on every deployment URL. There is no
      proxy read timeout to set. The maximum duration of the Function is the ceiling. This is 300s
      by default, against the 45s worst case
      ([`deployment.md`](deployment.md#vercel--the-live-deployment)). The TLS half is confirmed
      live.*
      *The 300s value is the documented default of Vercel, and nobody has tested it. No provider key
      is set there, so the slowest request there took 5.2s. Thus the test of a 45s request on the
      platform goes with the blocker-1 smoke test.*
- [x] `.env` is correctly gitignored and untracked (verified). Make sure that the deploy platform
      uses its secret store and not a mounted `.env`. *`.env` is gitignored, untracked and excluded
      by `.dockerignore`. `make docker-run` passes both keys from the environment of the caller,
      and it never mounts a file. [`deployment.md`](deployment.md#secrets) tells which platform
      store to use. It also tells you not to mount a `.env`. The selection of the store is a
      deploy-time action.*

---

## Sequencing — how the open issues gated the blockers

**All three issues (#4, #5, #6) are now closed.** See blockers 2 and 7. We keep this section as the
record of the dependency analysis that set the phase order. The re-record hazard that it describes
is still live for the next cassette record.

All three issues were actionable against `main`, because both gates passed. Thus **nothing in this
checklist blocked the issues**. The dependencies were in the opposite direction.

| Issue | Blocks | Why |
|---|---|---|
| [#4](https://github.com/inertialabsxyz/promo-kit/issues/4) social concurrency | **Blocker 1**, final smoke test · **Blocker 5**, error-rate alert | The pass condition of the smoke test is four `status:"ok"` slots against a live key. With #4 open, social returns `status:"error"` on real traffic. Thus nobody can sign off the container item. Also, nobody can calibrate the alert against a signal that fires all the time. |
| [#5](https://github.com/inertialabsxyz/promo-kit/issues/5) cassette skip guard · [#6](https://github.com/inertialabsxyz/promo-kit/issues/6) cassette routing | **Blocker 4**, input length caps | Neither issue stops CI from a green result. The cassettes are committed, and both asset dirs have content on `main`. Thus `make check` passes in CI today. The issues block a **re-record**. Cassette keys are a SHA-256 of `(model, temperature, system, user)`. Thus a cap on `description` truncates the long-copy golden events, changes the user prompt and misses every affected cassette. In that forced re-record, #6 puts email cassettes into `social/` by mistake, and the guard of #5 makes `make check` red during the run. |

Notes on the order:

- **#5 and #6 are independent of each other.** The branches of both start from `main`, and both
  edit `tests/integration/test_social_api.py`. But they edit regions that are not adjacent. The
  skip guard is at lines 23–25, and the provider factory is at 46–61. Thus they merge cleanly in
  either order.
- **#4 touches only `social.py`**, and it changes no prompt. Thus the current cassettes stay valid.
  It does not interact with #5 or #6.
- **Where they land on the critical path:** #4 is step 1. #5 and #6 gate only the input caps of
  blocker 4. Thus they go immediately **before step 3**. They are cheap and test-only, so you can do
  them earlier if it is convenient. But they are not a prerequisite for steps 0–2.

---

## Explicitly out of scope for the first live deployment

These items are deferred by design. Do **not** do them earlier without an explicit decision. Each
item records *why* it is deferred. Each item also records the **trigger** that puts it into scope.

> **Scope sweep, end of the hardening run.** We checked every item below against the merged code.
> The results are:
>
> - No `202`/poll mode and no job store.
> - No object store/CDN and no upload path. The poster is still an inline `data:` URL.
> - No metrics endpoint and no metrics client dependency.
> - No Layer 2 evals. `tests/eval/` is EV-1…EV-8 only.
> - No persistence and no publish function.
> - No tenancy and no billing.
> - Still exactly one poster template at one size (`templates/poster/default.html`).
>
> Runtime dependencies did not change, except for what the hardening required. **No deferred item
> was done earlier**, and every trigger below is still recorded. Rate limiting is the one place
> where we *considered* a deferred item. A shared Redis store makes the per-key bound exact across
> instances. We intentionally did not do it. The limiter is in process, and `deployment.md` records
> the consequence.

- **Job-based execution mode** (`202` + poll/webhook,
  [architecture §6](promo-kit-architecture.md#6-execution-model-sync-vs-job)). Synchronous is the
  documented v1 default. We expect the host to call promo-kit off its own critical path. *Trigger:* the
  measured p95 latency (blocker 2) is more than the background job of the host tolerates. Another
  trigger is that the host wants to show progress for each asset. Note the caveat of §6: a job store
  adds state again, and it must stay ephemeral to keep D1.
- **Object store / CDN for posters** (architecture §9). Inline `data:` URLs keep the service fully
  stateless, and that is the main purpose of D1. *Trigger:* the measured response size breaks the
  host, or the host asks for a URL that it can hotlink.
- **Prometheus / metrics endpoint.** Structured logs plus one alert (blocker 5) is the honest
  minimum for a pilot with a single host. A metrics stack is the next increment, not the first.
  *Trigger:* more than one host, or a latency or cost trend that logs cannot answer.
- **Layer 2 quality evals — EV-9 brand-voice fit**
  ([requirements §12](promo-kit-requirements.md#12-evaluation)). **The trigger fired, and we acted
  on it.** The trigger was the first candidate prompt change after the hardening run. That change
  shortens the Instagram brief of social, or splits its per-cadence calls, to cut the social latency
  of about 24s. §12 says that such a change must not ship blind. **EV-10 and EV-11 are now
  implemented** in `tests/quality/`. They use a pairwise LLM-as-judge and `make test-quality`, and
  they are billed by necessity.

  The judge reads a (baseline, candidate) pair that no cassette contains, so that call cannot be
  replayed. All other steps are offline. `make eval-baseline` replays the committed cassettes at no
  cost. **EV-9 stays deferred**, and the reason is not an engineering reason. EV-9 scores output
  against the example posts that the host supplies, and the golden set has none. See the
  brand-voice corpus item under Adoption-stage.

  *Trigger:* the centre supplies its best posts. At that point, EV-9 needs only a rubric, because
  the harness already exists.
- **Layer 3 production metrics — EV-12 minor-edit publish rate, EV-13 regeneration rate.** These
  metrics require the *host* to report edit distance and regeneration counts back. promo-kit is
  stateless, so it cannot observe them. *Trigger:* the edit UI of the host ships. EV-12 is the best
  proxy of §11 for real output quality. It is worth a request as part of that work.
- **Additional poster templates and sizes** (1080×1920 Stories, 1080×1080 square). FR-3 limits v0
  to the 4:5 default. `templateId` selection already works, so this is content, not architecture.
  *Trigger:* the centre asks for Stories.
- **Persistence, publishing, analytics, multi-tenancy and billing.** These are permanently out of
  scope per [requirements §3](promo-kit-requirements.md#3-scope) and D1. They are not deferred.
  They are *excluded*. If you add any of them, you change what promo-kit is.

---

## Adoption-stage (after the first events go out)

- **Brand-voice corpus.** D3 puts brand voice in few-shot examples that each request supplies. The
  link-fetch path of FR-8 exists. But nobody has selected the best posts of the centre yet. Until
  the calls of the host include real examples, the output is at best generically on-brand. This is
  the cheapest quality improvement available. It needs the judgement of the centre, not
  engineering.

  It now also **blocks EV-9**. The Layer 2 harness exists, and EV-9 needs only a rubric. But
  nobody can score brand-voice fit against examples that nobody selected. A score against invented
  examples measures fit to fiction.
- **Poster theming.** Templates expose colours, fonts and logo as CSS variables (D4). They ship
  with a neutral default. The centre has no current brand template (§10 resolved Q5). Thus this is
  a design conversation for the time after the staff start to see posters.
- **The host's review/edit/approve UI.** The host side owns it (promo-tor and efimera ticket) per
  D1/D5. Nothing in this repo delivers it. But it is the actual gate on the §11 success metric. Four
  perfect drafts that the staff cannot easily edit still cost hours. We recommend that you confirm the
  plan of the host for this UI before you count the integration as done.
- **`PROMOKIT_LANDING_POLISH`.** It is off by default. The deterministic landing path always works,
  and the polish degrades back to it. Set it to on intentionally, after a Layer 2 eval shows that it
  actually improves the copy. Layer 2 now exists, but it does **not** cover this flag. EV-10 judges
  only the LLM-authored social and email assets. Landing is deterministic assembly unless this flag
  is set.

  Thus there is nothing for a rubric to compare until the flag is set. This bullet waits for an eval
  that judges the polished landing body against the deterministic one.
