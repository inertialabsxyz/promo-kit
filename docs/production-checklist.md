# promo-kit — Production Checklist

**Scope:** what must be true before promo-kit can run as a **live plugin against the culture
centre's ticket system**, generating real assets for real events. Deliberately *not* the
multi-tenant SaaS bar — no billing, no accounts, no job queue, no object store. Those are §3
out-of-scope or Phase-2 concerns.

**Status at time of writing** (`main` @ `2f9adf3`): all six delivery phases
([architecture §13](promo-kit-architecture.md#13-phased-delivery)) are merged. `make check` →
101 passed. `make test-eval` → 177 passed, 1 skipped. Every functional requirement FR-1…FR-10 is
implemented and eval-covered. **The gap is not features — it is that nothing has ever run outside
a test process.** There is no container, no CI, no log line, and the flagship asset has a known
failure on live traffic that the offline suite cannot see.

---

## Critical path — the go/no-go order

The eight blockers do not gate the pilot equally. For a single supervised event against the culture
centre's ticket system, work them in this order. Steps 0–3 gate a first watched run; the hardening
tail below gates *real* traffic (with one exception, noted there).

0. **Measure real end-to-end latency, once, against the live provider** (blocker 2, final bullet).
   Every content test replays cassettes, so *no latency number in this repo is real*. This one
   measurement gates the 20s per-asset budget for **all four** generators, the retry window
   (blocker 6), and the sync-vs-job deferral. Do it before committing to any timeout-sensitive fix —
   it may show the budget is tight even after the concurrency fix (Instagram was already ~13s in the
   recording pass). If the number says 20s is not enough even after step 1, that **supersedes issue
   #4's "Do Not Touch: `config.py`" constraint** — the issue assumes concurrency alone closes the
   gap, and step 0 is what tests that assumption.
1. **Make the flagship asset actually return** — blocker 2 (issue #4) **plus blocker 4's async
   brand-voice fix, which ships with it**. Social fails soft to `status:"error"` on every live
   request today (~26s vs 20s). The sync `httpx.get` in `resolve_brand_voice` runs on the event loop
   inside the same budget, so `gather()`-ing the platform calls alone does not prove the budget —
   the rest of blocker 4 (caps, SSRF policy) stays at step 3. Until both land, the product does not
   function and blocker 1's smoke test cannot be signed off (see **Sequencing** below).
2. **Ship a deployable artifact** — blocker 1. Mechanical but absolute: no `Dockerfile` means nothing
   runs outside a checkout. The image build itself is independent of step 1 and can proceed in
   parallel; only its smoke test gates on step 1.
3. **Close the two resource-exhaustion paths** — blocker 3 (browser-per-request) and blocker 4
   (unbounded input · SSRF). Decide the **concurrency & memory model once, at step 1**:
   `gather()`-ing social, reusing/pooling the browser, and a concurrency cap are a single design,
   not three independent fixes. The decision is made before step 1 ships; the implementation lands
   across steps 1, 3, and the tail (blocker 8's rate limit is the same question at the edge). Do
   them piecemeal and the container still OOMs.

**Then, in parallel — the hardening tail** (a supervised run is its own observability, so these gate
*real* traffic, not a first watched run — **except TLS termination in blocker 8, which gates any run
over a network**, since without it the API key crosses in plaintext): blocker 5 (observability, so a
silent 100% error rate *pages* rather than hides — the highest-value item here), blocker 6 (retry
window), blocker 7 (CI), blocker 8 (rate limiting, key rotation, TLS).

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
- **Who actually integrates:** the ticket system is the client, not a person. It calls
  `POST /promokit` off its own request path, stores the JSON, and renders the edit form. promo-kit
  is a plugin with no coupling to its database or code (D1, NFR-1).
- **What they need that the test suite doesn't cover:** a deployable artifact, social copy that
  actually returns on live traffic rather than timing out, and enough logging that a failed asset
  is noticed by someone other than the person who happened to be watching.

Sources: [`docs/promo-kit-requirements.md`](promo-kit-requirements.md) §1, §6, §11 ·
[`docs/promo-kit-architecture.md`](promo-kit-architecture.md) §9, §10, §11.

---

## Blockers — must complete before the service faces a real host

### 1. There is no deployable artifact (NFR-8)

NFR-8 and [architecture §8/§9](promo-kit-architecture.md#9-deployment) both specify a single
containerised Python service bundling the Playwright Chromium runtime. **No `Dockerfile` exists in
the repo.** Today the only way to run promo-kit is `uv run uvicorn` from a checkout.

- [ ] Add a `Dockerfile` on a Playwright Python base image (e.g.
      `mcr.microsoft.com/playwright/python`) so Chromium and its system libs ship with the image —
      `make install`'s `playwright install chromium` step must be baked in, not run at boot.
- [ ] Pin the Python version. `pyproject.toml` declares `requires-python = ">=3.11"` and mypy
      targets `3.11`, but the local `.venv` is **3.14** — the gate has never run on the version the
      container will use. Pick one, pin it in the image, and run `make check` on it.
- [ ] Verify `templates/` ships inside the image and resolves.
      `poster._template_dir()` uses `Settings.poster_template_dir` if it exists, else falls back to
      `Path(__file__).parents[3] / "templates" / "poster"` — a **repo-layout** path that will not
      exist under a site-packages install. Set `PROMOKIT_POSTER_TEMPLATE_DIR` explicitly in the
      image and confirm `available_templates()` is non-empty at runtime, not just in tests.
- [ ] Run as a non-root user; Chromium under root in a container is a needless privilege.
- [ ] Wire a container healthcheck to `GET /health` (already unauthenticated, already returns
      `{"status":"ok"}`) and use it for readiness/liveness on the platform.
- [ ] Size the instance for Chromium. Architecture §9 budgets ~300MB for the runtime; see
      blocker 3 — actual peak is per-concurrent-request, not per-container.
- [ ] Smoke test the built image end to end: `POST /promokit` with a real key over HTTPS returns
      four `status:"ok"` slots, and the poster `data:` URL decodes to a 1080×1350 PNG.

### 2. Social copy fails on live traffic — [issue #4](https://github.com/inertialabsxyz/promo-kit/issues/4)

The highest-severity functional defect, and the one the offline suite structurally cannot catch.
`SocialGenerator.generate` (`src/promokit/generators/social.py:184`) loops over platforms and
`await`s the provider **inside** the loop, so a request is the *sum* of round trips. Instagram
completions measured ~13s during the cassette recording pass; the default platform list is
`["instagram","x"]`, so the normal case is ~26s against the 20s per-asset budget
(`config.py` `asset_timeout_seconds`, applied by `orchestrator._run_generator`). The social slot
therefore fails soft to `status:"error"` on real traffic — correctly, per FR-9, for a
non-existent problem. Every content-bearing test replays cassettes, and cassette reads are
instant, so CI is green.

- [ ] Fan the per-platform calls out with `asyncio.gather`, preserving platform ordering. Issue #4
      has the full brief, including the "do not raise the timeout, that masks it" constraint.
- [ ] Add the concurrency test the issue specifies (provider double that sleeps and records start
      timestamps) — this is the regression guard that makes the class of bug visible.
- [ ] **#4 is necessary but not sufficient — pair it with the async brand-voice fix in blocker 4.**
      `resolve_brand_voice` is a **synchronous** `httpx.get` (5s timeout per URL) called on the
      *first line* of `SocialGenerator.generate` (`social.py:180`) and again in
      `EmailGenerator.generate` (`email.py:108`) — inside the per-asset timeout, on the event loop.
      With `brandVoiceExamples` containing URLs (the path the README's own example request shows),
      it stalls the loop for both generators *and* blocks poster and landing, so social can still
      exceed 20s after the platform calls are concurrent. Ship the two together or the budget is
      still unproven.
- [ ] **Separately: measure the real end-to-end latency once, against the live provider, and
      record the number.** Cassette replay means no test in this repo knows how long a real request
      takes. Until someone times it, the 20s budget is unvalidated for *every* generator, not just
      social.

### 3. Poster rendering launches a whole browser per request

`poster._render_html` opens `async_playwright()` and `chromium.launch()` on **every** render and
closes it in `finally`. That is a full browser cold start (~1–2s) per poster and several hundred MB
resident per *concurrent* request — with no pooling and no concurrency cap. Two simultaneous
`POST /promokit` calls mean two Chromium processes; ten mean ten, and the container OOMs before the
per-asset timeout fires.

- [ ] Reuse one browser across requests (launch on app startup, close on shutdown) or bound
      concurrent renders with a semaphore. Either is fine; unbounded per-request launch is not.
- [ ] Load-test the chosen shape at the concurrency the host will actually produce, and set the
      container memory limit from the measurement.
- [ ] **Fix the remote-image race.** `page.set_content(..., wait_until="domcontentloaded")` does
      not wait for `event.imageUrl` to load, so the screenshot can be taken before the event image
      paints — a silently image-less poster. Tests don't catch it because the golden set's image
      URLs are unreachable `example.org` placeholders that would be blank either way. Wait on the
      image (or `networkidle` with a bounded timeout) and assert against a real reachable image.
- [ ] Bound the image fetch: a host-supplied `imageUrl` is fetched by the browser with no timeout,
      no size cap, and no scheme/host restriction. See blocker 4 — same class of problem.

### 4. Untrusted input is not bounded at the boundary

[Architecture §10](promo-kit-architecture.md#10-security--compliance) requires input to be
"validated and length-bounded before prompting". Pydantic validates *shape* only — `EventIn` and
`Options` in `src/promokit/schemas.py` carry no bounds at all. Note the schemas are a frozen Phase-1
contract; adding constraints is a deliberate contract change, not a drive-by edit.

- [ ] **Cap free-text length.** `title`, `description`, `venue`, `price`, `tweakHint` and each
      `brandVoiceExamples` entry are unbounded `str`. A megabyte description goes straight into the
      prompt at the caller's choosing and the service's cost.
- [ ] **Allowlist `platforms` and cap its length.** `Options.platforms` is a free-form
      `list[str]`, and `social.limit_for()` deliberately falls back to a *permissive* limit for
      unknown names. One request with 100 arbitrary platform strings is 100 LLM calls. This is the
      cheapest amplification vector in the service.
- [ ] **Cap `brandVoiceExamples` count** — each URL entry is a separate outbound fetch.
- [ ] **Constrain brand-voice link fetching (SSRF).** `brandvoice._fetch_text` calls
      `httpx.get(url, follow_redirects=True)` on a **caller-supplied URL** with no scheme check, no
      private-IP/loopback block, and no response size cap. A host can make the service fetch its
      own cloud metadata endpoint or an internal address and (via `_strip_html`) feed the body into
      an LLM prompt whose output is returned to the caller. Add a scheme + host policy, block
      private ranges, cap the body size, and keep the existing fail-soft "unreachable URL is
      skipped" behaviour (FR-8).
- [ ] **Make that fetch async.** `_fetch_text` is a **synchronous** `httpx.get` with a 5s timeout,
      called from inside the async request path — it blocks the event loop, so brand-voice URLs
      serialise the *entire* four-way fan-out and eat into every asset's budget. Switch to
      `httpx.AsyncClient` (or offload to a thread).
- [ ] Set a request body size limit at the proxy/ASGI layer.

### 5. Nothing is observable (NFR-4, NFR-5)

Both are declared and neither is implemented. `structlog` is a **declared dependency with zero
usages in `src/`** — `grep -rn "structlog\|logger" src/` returns only packaging metadata.
`Completion` carries `input_tokens`/`output_tokens` "for cost accounting (NFR-5)" and **nothing
reads them**. [Architecture §11](promo-kit-architecture.md#11-failure-handling) requires all
failures logged with a correlation id — none exists. In production this means a generator failing
soft is completely invisible: the host gets a `status:"error"` string and no one else ever knows.

- [ ] Structured logging via `structlog`: one line per request with a correlation id, and one per
      asset with name, outcome, and duration. Scrub event free-text per §10.
- [ ] Log the fail-soft path explicitly. `orchestrator._run_generator` swallows every exception
      into `_error_asset` — that `except Exception` is the single most important place in the
      service to emit a log line, and it emits nothing.
- [ ] Aggregate token usage per request and log it (NFR-5). The data is already on `Completion`;
      it just needs to be summed and surfaced. This also unblocks **EV-14** (per-asset latency,
      tokens, cost), which is unimplementable today.
- [ ] Alert on sustained `status:"error"` rate per asset and on `/health` failure. A quiet 100%
      social-error rate is exactly blocker 2's failure mode — it must page, not hide.
- [ ] Never log the provider key or the client API key (already `SecretStr`-masked in `Settings`;
      confirm nothing stringifies them once logging exists).

### 6. Provider-error retry is unconfigured (architecture §11)

§11 specifies "provider errors retried with backoff a small number of times within the asset's
timeout". There is no retry logic in `src/`. `AsyncAnthropic` does retry twice by default, so the
behaviour is *partly* inherited — but it is unconfigured, undocumented, and not bounded against
`asset_timeout_seconds`, so a retried 429 can consume the whole 20s budget and surface as
`generator timed out`.

- [ ] Set `max_retries` explicitly on the client and confirm the retry window fits inside the
      per-asset timeout rather than exceeding it.
- [ ] Confirm §11's total-outage case: an unreachable provider currently yields four
      `status:"error"` slots and a `200`, not the `502` §11 describes. Decide which behaviour is
      correct and make code and doc agree.

### 7. No CI — the gates are honour-system

There is **no `.github/` directory**. `make check` and `make test-eval` are the repo's own
mandated pre-commit and pre-PR gates
([`.claude/rules/testing.md`](../.claude/rules/testing.md)) and neither has ever run anywhere but a
developer's laptop.

- [ ] Add a workflow running `make check` on every push and PR.
- [ ] Add `make test-eval` on PRs touching `src/promokit/generators/**`, `providers/**`,
      `schemas.py`, or a prompt. It replays cassettes and runs fully offline (verified: 177 passed
      in 15s with no network), so it is CI-safe.
- [ ] Ensure `PROMOKIT_RECORD` is never set in CI — a recording pass makes live provider calls.
- [ ] Fix the two test-infra defects that make the gate untrustworthy, both already written up:
      - [ ] [#5](https://github.com/inertialabsxyz/promo-kit/issues/5) — `test_social_api.py`'s
            skip guard checks only the social cassette dir, but two of its three tests drive the
            full fan-out and need email cassettes too. In any partial-recording state `make check`
            goes red for a reason unrelated to the change under test. Dormant on `main`; resurfaces
            the next time anyone records one asset without the other.
      - [ ] [#6](https://github.com/inertialabsxyz/promo-kit/issues/6) — the social recording pass
            writes the **email** generator's cassette into `cassettes/social/` (one of the 38 files
            on `main` is an email payload). Inert on replay, recurs on every recording run.

### 8. Operational hardening

- [ ] **Rate limiting.** None exists. A single authenticated caller can drive unbounded LLM spend
      and unbounded Chromium launches. Bound requests per key, at minimum at the proxy.
- [ ] **API key management.** `PROMOKIT_API_KEY` is one static shared secret with no rotation path
      and no per-host key. Acceptable for one host; document the rotation procedure. Auth itself is
      correct — constant-time compare, fails closed with no key configured (`auth.py`), covered by
      integration tests.
- [ ] Confirm on the live host that every route except `GET /health` requires the key, and that
      `/docs` exposure is a deliberate decision.
- [ ] **Response size.** Every kit inlines the poster as a base64 `data:` URL — a ~1080×1350 PNG in
      JSON on every response. Measure it, confirm the host tolerates it, and check no proxy body
      limit sits below it. (Architecture §9 offers an object store as the alternative — deferred,
      see below.)
- [ ] Terminate TLS in front of the service and set sane proxy timeouts above the ~20s worst case.
- [ ] `.env` is correctly gitignored and untracked (verified) — confirm the deploy platform's
      secret store is used rather than a mounted `.env`.

---

## Sequencing — how the open issues gate the blockers

All three issues are actionable against current `main` (both gates pass), so **nothing in this
checklist blocks the issues**. The dependencies run the other way.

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
- **Layer 2 quality evals — EV-9 brand-voice fit, EV-10 copy quality, EV-11 regeneration steering**
  ([requirements §12](promo-kit-requirements.md#12-evaluation)). These are rubric-based
  LLM-as-judge and gate *prompt/model changes*, not deployment. Layer 1 (all eight EVs, green)
  covers the contract and the D2 fact-grounding trust guarantee, which is what a live deployment
  actually rests on. *Trigger:* the first prompt or model change after go-live — at that point
  EV-9…EV-11 must exist, or the change ships blind.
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
  available, and it needs the centre's judgement, not engineering.
- **Poster theming.** Templates expose colours/fonts/logo as CSS variables (D4) and ship with a
  neutral default. The centre has no existing brand template (§10 resolved Q5), so this is a design
  conversation to have once posters are landing in front of them.
- **The host's review/edit/approve UI.** Owned by the ticket system per D1 — nothing in this repo
  delivers it. It is nonetheless the actual gate on the §11 success metric: four perfect drafts the
  staff cannot conveniently edit still cost hours. Worth confirming the host's plan for it before
  counting the integration as done.
- **`PROMOKIT_LANDING_POLISH`.** Off by default; the deterministic landing path always works and
  the polish degrades back to it. Turn it on deliberately, after Layer 2 evals exist to show it
  actually improves the copy.
