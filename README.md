# promo-kit

A standalone, **stateless** HTTP service that turns an event's basic details into a bundle of
editable marketing assets — a "promo kit".

Give it a title and a description (plus optional image, date, category, venue, price) and it
returns four assets, each individually editable and each carrying its own status:

| Asset | What you get |
|---|---|
| **Social copy** | announce / mid-cycle / last-call variants per platform (Instagram, X) |
| **Poster image** | an HTML/CSS template rendered to a 1080×1350 PNG via headless Chromium |
| **SEO landing content** | meta title/description, body copy, and schema.org `Event` JSON-LD |
| **Email draft** | subject + HTML body with an `{{unsubscribe}}` placeholder |

Everything generated is a **draft** for a human to review, edit, and approve. promo-kit publishes
nothing and stores nothing — the host owns storage, edits, and publishing. It runs independently
of any host system and is consumed solely over the HTTP API, so it behaves as a plugin with no
coupling to the host's database or code.

Specs: [`docs/promo-kit-requirements.md`](docs/promo-kit-requirements.md) ·
[`docs/promo-kit-architecture.md`](docs/promo-kit-architecture.md).

---

## Setup

Configure at minimum the client API key and a provider key:

```bash
export PROMOKIT_API_KEY=<the key clients will present>
export PROMOKIT_ANTHROPIC_API_KEY=sk-ant-...
```

### Run it as a container — the deployment path

The container is the deployable artifact (NFR-8): it bundles the Playwright Chromium runtime, so
nothing is downloaded at boot.

```bash
make docker-build
make docker-run          # detached on :8000, memory-capped, --ipc=host
curl -fsS localhost:8000/health
```

Building, running, sizing, secrets, key rotation, TLS and proxy timeouts are all in
**[`docs/deployment.md`](docs/deployment.md)** — read it before deploying.

### Run it from a checkout — for development

Requires Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/). CI and the container both run
**3.12**; the local venv may be newer.

```bash
make install     # dev dependencies + the Playwright Chromium runtime for poster rendering
uv run uvicorn promokit.app:app --host 0.0.0.0 --port 8000
```

`GET /health` returns `{"status": "ok"}` and needs no auth — use it for readiness/liveness.
Interactive API docs are served at `/docs`.

---

## API

Full contract: [architecture §5](docs/promo-kit-architecture.md#5-api-design).

### Auth

Every generation endpoint requires a static API key as a bearer token. Missing or invalid
credentials get a `401`. The service **fails closed**: with no `PROMOKIT_API_KEY` configured,
every request is rejected.

```
Authorization: Bearer <PROMOKIT_API_KEY>
```

Provider (LLM) keys are server-side only and are never echoed in a response or a log.

### Tracing

Send an `X-Request-ID` header and it becomes the request's correlation id, so the host's own trace
id appears on every log line promo-kit writes for that request. Anything malformed — too long, or
outside `[A-Za-z0-9._:-]` — is replaced by a generated id rather than rejected.

### `POST /promokit`

Event in, full promo kit out. Only `title` and `description` are required.

```bash
curl -X POST localhost:8000/promokit \
  -H "Authorization: Bearer $PROMOKIT_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{
    "event": {
      "title": "Jazz Night at the Old Mill",
      "description": "An intimate evening of live jazz featuring the Riverside Quartet.",
      "imageUrl": "https://example.org/img/jazz-night.jpg",
      "category": "Music",
      "eventDate": "2026-08-01T19:00:00+01:00",
      "venue": "The Old Mill, Riverside Hall",
      "price": "£15"
    },
    "options": {
      "platforms": ["instagram", "x"],
      "brandVoiceExamples": ["a past post in our voice", "https://example.org/another-post"]
    }
  }'
```

Response `200`:

```json
{
  "generatedAt": "2026-07-30T11:04:22.518Z",
  "assets": {
    "social":  { "status": "ok", "variants": [
      { "variant": "announce", "platform": "instagram", "text": "..." }
    ]},
    "poster":  { "status": "ok", "imageUrl": "data:image/png;base64,...", "templateId": "default" },
    "landing": { "status": "ok", "metaTitle": "...", "metaDescription": "...",
                 "bodyHtml": "...", "jsonLd": { "@type": "Event" } },
    "email":   { "status": "ok", "subject": "...", "bodyHtml": "..." }
  }
}
```

Notes on the shape:

- The four generators run **concurrently**, each under its own timeout
  (`PROMOKIT_ASSET_TIMEOUT_SECONDS`).
- Generation is **fail-soft**: a generator that fails or times out yields
  `{"status": "error", "message": "..."}` for *that slot only*. Its siblings still return and the
  overall response is still `200`.
- `options.platforms` produces the announce/mid/last-call cadence for each platform listed.
- `options.brandVoiceExamples` accepts pasted post text or URLs. URLs are fetched and reduced to
  text; an unreachable URL is skipped rather than failing the request.
- `event.imageUrl` is fetched by the renderer, so it is treated as untrusted: `http(s)` only, never
  a private/loopback/link-local target, re-checked on every redirect hop, and held to
  `PROMOKIT_POSTER_IMAGE_MAX_BYTES`. A rejected image costs the poster its hero, not the asset.
- The poster comes back as an inline `data:` URL — promo-kit is stateless and hosts no files, so
  the host stores the PNG. A response is ~500KB; check no proxy body limit sits below it
  ([`docs/deployment.md`](docs/deployment.md#response-size--check-the-limit-in-the-other-direction)).
- Requests are rate limited per API key (`PROMOKIT_RATE_LIMIT_PER_MINUTE`); over the budget is a
  `429` with `Retry-After`.

### `POST /promokit/regenerate`

Re-roll a single asset with an optional free-text steering hint, without rebuilding the others.

```bash
curl -X POST localhost:8000/promokit/regenerate \
  -H "Authorization: Bearer $PROMOKIT_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{
    "asset": "social",
    "event": { "title": "Jazz Night at the Old Mill", "description": "An intimate evening..." },
    "options": { "tweakHint": "more playful, mention the free riverside parking" }
  }'
```

`asset` is one of `social` | `poster` | `landing` | `email`. The response is that single asset
object, in the same shape as its slot above.

### Errors

| Status | When |
|---|---|
| `400` | Validation error — structured `{ "error": "validation_error", "details": [...] }` |
| `401` | Missing or invalid API key |
| `429` | Over the per-key rate limit; carries a `Retry-After` header with the seconds to wait |

Per-asset failures are **not** errors at the HTTP level: they come back as `200` with
`status: "error"` on that slot. A total provider outage is also a `200` — every provider-backed
slot reports `status: "error"` and the deterministic slots still return usable output, so callers
detect an outage from the per-asset `status` fields rather than from the HTTP status
([architecture §11](docs/promo-kit-architecture.md#11-failure-handling)).

#### Input bounds

Every free-text field is length-bounded and `platforms` is an allowlist, so an oversize or unknown
value is a structured `400` — never a `500`, and never a prompt built from a megabyte of input.
The limits are configuration; see [Configuration](#configuration) for the defaults.

| Field | Bound |
|---|---|
| `event.title` | `PROMOKIT_MAX_TITLE_CHARS` |
| `event.description` | `PROMOKIT_MAX_DESCRIPTION_CHARS` |
| `event.imageUrl` · `category` · `eventDate` · `venue` · `price` | `PROMOKIT_MAX_SHORT_FIELD_CHARS` each |
| `options.tweakHint` | `PROMOKIT_MAX_HINT_CHARS` |
| `options.platforms` | `instagram` and `x` only, at most `PROMOKIT_MAX_PLATFORMS` entries |
| `options.brandVoiceExamples` | at most `PROMOKIT_MAX_BRAND_VOICE_EXAMPLES` entries, each `PROMOKIT_MAX_BRAND_VOICE_CHARS` |

---

## Configuration

All settings are read from `PROMOKIT_`-prefixed environment variables (or a local `.env`).
Provider, model, timeouts, platform list, bounds, and template paths are configuration, not code.
**This table is the single source of truth for the defaults** —
[`docs/deployment.md`](docs/deployment.md) covers what each one means in a deployment and does not
restate them.

### Secrets

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_API_KEY` | *(empty — rejects all)* | The key clients present as a bearer token |
| `PROMOKIT_ANTHROPIC_API_KEY` | *(empty)* | Anthropic provider key, server-side only |

### Provider and generation

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_PROVIDER` | `anthropic` | `anthropic` \| `cassette` (offline replay) \| `stub` |
| `PROMOKIT_MODEL` | `claude-sonnet-4-6` | Pinned model — fixed for reproducible evals |
| `PROMOKIT_TEMPERATURE` | `0.0` | Fixed low temperature, same reason |
| `PROMOKIT_MAX_TOKENS` | `4096` | Per-completion cap — must hold three Instagram captions |
| `PROMOKIT_ASSET_TIMEOUT_SECONDS` | `45.0` | Per-generator timeout backing fail-soft — sized from [`docs/latency-baseline.md`](docs/latency-baseline.md) |
| `PROMOKIT_PROVIDER_MAX_RETRIES` | `1` | Provider-error retry budget, bounded to fit inside the per-asset timeout (architecture §11) |
| `PROMOKIT_PROVIDER_TIMEOUT_SECONDS` | `35.0` | Per-attempt provider request timeout — above the slowest measured completion, below the asset budget |
| `PROMOKIT_PLATFORMS` | `["instagram","x"]` | Default social platform list |

### Bounds on untrusted input

Architecture §10 requires input to be validated and length-bounded before prompting. Every cap sits
well above the golden set's maxima, so no real event is affected; exceeding one is a structured
`400` (EV-6, FR-10).

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_MAX_TITLE_CHARS` | `300` | Cap on `event.title` |
| `PROMOKIT_MAX_DESCRIPTION_CHARS` | `5000` | Cap on `event.description` |
| `PROMOKIT_MAX_SHORT_FIELD_CHARS` | `512` | Cap on each of `imageUrl`, `category`, `eventDate`, `venue`, `price` |
| `PROMOKIT_MAX_HINT_CHARS` | `500` | Cap on `regenerate`'s steering `tweakHint` |
| `PROMOKIT_MAX_PLATFORMS` | `2` | Max entries in `options.platforms` — each is an LLM call |
| `PROMOKIT_MAX_BRAND_VOICE_EXAMPLES` | `10` | Max brand-voice entries — each URL is an outbound fetch |
| `PROMOKIT_MAX_BRAND_VOICE_CHARS` | `5000` | Cap on one brand-voice snippet, pasted or fetched |
| `PROMOKIT_BRAND_VOICE_FETCH_TIMEOUT_SECONDS` | `5.0` | Per-URL fetch timeout; also bounds the poster's image wait |
| `PROMOKIT_BRAND_VOICE_MAX_BYTES` | `1000000` | Byte cap on a fetched brand-voice link body |
| `PROMOKIT_BRAND_VOICE_ALLOW_PRIVATE_HOSTS` | `false` | Leave `false`: it blocks private/loopback/link-local targets for both brand-voice links and `event.imageUrl` (SSRF) |
| `PROMOKIT_POSTER_IMAGE_MAX_BYTES` | `8000000` | Byte cap on the fetched `event.imageUrl`; sized for a real 1080×1350 hero |

### Runtime, limits and observability

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_RATE_LIMIT_PER_MINUTE` | `60` | Requests per API key over a sliding 60s window; over it is `429`. Counted **in process**, so the bound is per instance. `0` or less admits nothing |
| `PROMOKIT_MAX_CONCURRENT_RENDERS` | `2` | Simultaneous poster renders. Chromium is ~300MB per concurrent render, so this is what keeps peak memory a function of config |
| `PROMOKIT_LOG_LEVEL` | `INFO` | Level for the structured logger |
| `PROMOKIT_LOG_JSON` | `true` | JSON lines in production; `false` gives readable console output locally |

### Asset resources

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_POSTER_TEMPLATE_DIR` | `templates/poster` | Selectable poster templates (`*.html`). Set explicitly in the image — the fallback is a repo-layout path |
| `PROMOKIT_EMAIL_TEMPLATE_DIR` | `templates/email` | The email wrapper template (`default.html`). Set explicitly in the image, for the same reason |
| `PROMOKIT_CASSETTE_DIR` | `tests/eval/cassettes` | Recorded LLM responses for offline tests |

Two further flags are plain environment switches rather than settings:

| Variable | Purpose |
|---|---|
| `PROMOKIT_LANDING_POLISH` | Opt in to LLM polish of landing body copy. Off by default; the deterministic base path always works and the polish degrades back to it on any failure. |
| `PROMOKIT_RECORD` | Record LLM cassettes instead of replaying them. Requires a real provider key and makes **live, billed** calls. Never set in CI — the workflow pins it empty and asserts it. |
| `PROMOKIT_QUALITY` | Opt in to the Layer 2 quality evals (`tests/quality/`). Without it every test there skips. Makes **live, billed** judge calls; only `make test-quality` sets it. |

---

## Quality gates

```bash
make check        # lint + type-check + unit/integration tests — must pass before every commit
make test-eval    # Layer 1 deterministic evals over the golden set — must pass before every PR
make test-quality # Layer 2 rubric evals — LIVE AND BILLED, run by hand before a prompt change
```

`make check` is the hard pre-commit gate. `make test-eval` is the pre-PR gate for any change to a
prompt, generator, response schema, or provider adapter; it is kept out of `make check` because it
drives the full pipeline and is slower. Other targets: `make lint`, `make typecheck`, `make test`,
`make test-unit`, `make fix`, `make docker-build`, `make docker-run`.

Both gates also run in CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) on Python 3.12 —
the container's interpreter — along with a build of the image. `make test-eval` runs on pull
requests that touch a generator, a provider, the schema, a template, or the eval suite.

### Layer 1 evals

A frozen golden set of 18 representative events (`tests/eval/golden/events.json` — short and long
copy, missing optional fields, unicode, markup-significant characters) runs through the full
pipeline. Every assertion is objective and code-checkable — no human or model judgment
([requirements §12](docs/promo-kit-requirements.md#12-evaluation)).

| Eval | Asserts |
|---|---|
| **EV-1** Structured output | one request returns all four slots with well-formed, individually addressable fields |
| **EV-2** Social sizing | Instagram ≤ 2,200 chars / ≤ 30 hashtags; X ≤ 280 chars |
| **EV-3** Landing JSON-LD | valid schema.org `Event` with `name`, `startDate`, `location` |
| **EV-4** Email contract | subject + parseable HTML body + unsubscribe placeholder |
| **EV-5** Poster render | 1080×1350, non-empty, text neither clips nor overflows |
| **EV-6** Input validation | malformed requests return a structured `400`, never a `500` |
| **EV-7** Partial results | with one generator forced to fail, the other three still return |
| **EV-8** Fact grounding | input facts appear verbatim; no price, date, or year is invented |

Layer 3 (production metrics) is described in requirements §12; it needs the host to report usage
back and is not part of any gate here.

### Layer 2 quality evals

`tests/quality/` implements **EV-10** (copy quality) and **EV-11** (regeneration steering) as a
pairwise LLM-as-judge over the same golden set: the judge states a preference, and deterministic
code in `gate.py` owns every threshold and the pass/fail. Run `make test-quality` by hand before
shipping a change to a prompt, a generator's authoring logic, or the pinned model — that is the
trigger requirements §12 records for this layer.

It is **live and billed**, because the judge reads a (baseline, candidate) pair no cassette
contains. Two guards keep that deliberate: it lives outside `tests/eval/`, so neither `make check`
nor `make test-eval` can reach it, and every test skips unless `PROMOKIT_QUALITY=1`. The two halves
either side of the judge are free — `make eval-baseline` captures the accepted baseline by
replaying the committed cassettes, with no key and no network.

The judge itself is examined against the tester labels from the dev console (`make eval-agreement`).
[`docs/console-guide.md`](docs/console-guide.md) gives the tester procedure (Part 1) and the
procedure to evaluate the judge and change its rubric (Part 2).

**EV-9** (brand-voice fit) is not implemented: it scores output against the host's supplied example
posts, and the golden set has none. See [`docs/production-checklist.md`](docs/production-checklist.md).

### Offline testing

The suite runs offline and never calls a live model. Content-bearing tests replay cassettes —
real responses recorded once against the pinned model at fixed temperature and committed under
`tests/eval/cassettes/<asset>/`. A missing cassette is a deliberate hard error signalling prompt
drift; replay never falls back to the network. `StubLLMProvider` is used only where LLM content is
irrelevant (fail-soft, contract shape).

Record cassettes once, on a machine with a provider key, then commit them:

```bash
PROMOKIT_RECORD=1 PROMOKIT_ANTHROPIC_API_KEY=sk-ant-... make test-eval
```

EV-2 and EV-4 own the social and email cassettes and write them in that pass. The cross-asset
evals (EV-1, EV-8) and the whole-kit integration test are **replay-only** — they reuse those same
cassettes rather than recording their own, so they error during the recording pass. Re-run
`make test-eval` normally afterwards and everything replays offline.

---

## Layout

```
src/promokit/
  app.py            FastAPI app — both endpoints, structured 400s, correlation-id middleware
  auth.py           bearer API-key dependency (fails closed)
  config.py         PROMOKIT_* settings
  orchestrator.py   concurrent fan-out, per-asset timeouts, fail-soft assembly
  brandvoice.py     brand-voice examples: pasted text or fetched links (FR-8)
  browser.py        the process-wide Chromium and the render concurrency bound
  observability.py  structlog setup, correlation ids, token accounting, scrubbing
  ratelimit.py      per-key sliding-window limiter (429 + Retry-After)
  generators/       social · poster · landing · email, behind a frozen interface + registry
  providers/        LLMProvider protocol; Anthropic, cassette replay, and stub adapters
templates/          poster and email HTML/CSS templates (themed via CSS variables)
tests/              unit · integration · eval (golden set + cassettes)
docs/               requirements, architecture, deployment, latency baseline, production checklist
Dockerfile          the deployable artifact (Playwright base, Chromium baked in)
.github/workflows/  CI: make check, make test-eval, and the image build
```

---

## Deliberately out of scope

promo-kit is a pure generator. It does **not** persist promo kits, post to social networks, send
email, track analytics or conversions, or manage tenants and billing. Those belong to the host
(requirements §3, architecture §12).
