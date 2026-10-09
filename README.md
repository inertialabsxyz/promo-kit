# promo-kit

promo-kit is a standalone, **stateless** HTTP service. It changes the basic details of an event
into a bundle of editable marketing assets. This bundle is a "promo kit".

You give the service a title and a description. You can also give an image, a date, a category, a
venue, and a price. These other fields are optional. The service returns four assets. You can edit
each asset individually. Each asset has its own status.

| Asset | What you get |
|---|---|
| **Social copy** | Announce, mid-cycle, and last-call variants for each platform. The platforms are Instagram and X. |
| **Poster image** | An HTML/CSS template that headless Chromium renders to a 1080×1350 PNG |
| **SEO landing content** | A meta title, a meta description, body copy, and schema.org `Event` JSON-LD |
| **Email draft** | A subject and an HTML body with an `{{unsubscribe}}` placeholder |

All generated output is a **draft**. A human must review, edit, and approve it. promo-kit
publishes nothing and stores nothing. The host owns storage, edits, and publication.

promo-kit runs independently of a host system. Clients use it only through the HTTP API. Thus it
operates as a plugin and has no connection to the database or the code of the host.

Specifications: [`docs/promo-kit-requirements.md`](docs/promo-kit-requirements.md) ·
[`docs/promo-kit-architecture.md`](docs/promo-kit-architecture.md).

---

## Setup

Configure the client API key and a provider key. These two keys are the minimum configuration.

```bash
export PROMOKIT_API_KEY=<the key clients will present>
export PROMOKIT_ANTHROPIC_API_KEY=sk-ant-...
```

### Run it as a container — the deployment path

The container is the deployable artifact (NFR-8). It contains the Playwright Chromium runtime.
Thus, the service downloads nothing at boot.

```bash
make docker-build
make docker-run          # detached on :8000, memory-capped, --ipc=host
curl -fsS localhost:8000/health
```

**[`docs/deployment.md`](docs/deployment.md)** gives the full information about these topics:

- Build
- Run
- Resource sizes
- Secrets
- Key rotation
- TLS
- Proxy timeouts

Read this file before you deploy.

### Run it from a checkout — for development

You must have Python 3.11 or later and [uv](https://docs.astral.sh/uv/). CI and the container both
use Python **3.12**. The local venv can use a newer version.

```bash
make install     # dev dependencies + the Playwright Chromium runtime for poster rendering
uv run uvicorn promokit.app:app --host 0.0.0.0 --port 8000
```

`GET /health` returns `{"status": "ok"}`. It does not need auth. Use it for readiness and liveness
checks. The interactive API docs are at `/docs`.

---

## API

The full contract is in [architecture §5](docs/promo-kit-architecture.md#5-api-design).

### Auth

Each generation endpoint requires a static API key as a bearer token. If the credentials are not
present or not valid, the service returns a `401`. The service **fails closed**. If
`PROMOKIT_API_KEY` has no value, the service rejects every request.

```
Authorization: Bearer <PROMOKIT_API_KEY>
```

Provider (LLM) keys stay on the server only. The service never includes these keys in a response
or in a log.

### Tracing

You can send an `X-Request-ID` header. If you do, its value becomes the correlation id of the
request. Thus the trace id of the host appears on each log line that promo-kit writes for that
request. A value is malformed if it is too long or if it has characters outside
`[A-Za-z0-9._:-]`. The service does not reject a malformed value. It replaces the value with a
generated id.

### `POST /promokit`

Send an event and receive a full promo kit. Only `title` and `description` are required.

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

Notes about the shape of the response:

- The four generators run **concurrently**. Each generator has its own timeout
  (`PROMOKIT_ASSET_TIMEOUT_SECONDS`).
- Generation is **fail-soft**. If a generator fails or times out, *only that slot* contains
  `{"status": "error", "message": "..."}`. The other slots still return. The overall response is
  still `200`.
- `options.platforms` gives the announce, mid, and last-call cadence for each platform in the list.
- `options.brandVoiceExamples` accepts pasted post text or URLs. The service fetches each URL and
  reduces it to text. If a URL is not reachable, the service skips it. The request does not fail.
- The renderer fetches `event.imageUrl`. Thus the service treats it as untrusted. These rules
  apply to it:
  - Only `http(s)` is permitted.
  - The target is never a private, loopback, or link-local address.
  - The service checks the target again at each redirect hop.
  - The image must not be larger than `PROMOKIT_POSTER_IMAGE_MAX_BYTES`.

  If the service rejects the image, the poster has no hero image. The poster asset does not fail.
- The poster comes back as an inline `data:` URL. This is because promo-kit is stateless and hosts
  no files. The host stores the PNG. A response is about 500KB. Make sure that no proxy body limit
  is lower than this size
  ([`docs/deployment.md`](docs/deployment.md#response-size--check-the-limit-in-the-other-direction)).
- The service applies a rate limit to the requests of each API key
  (`PROMOKIT_RATE_LIMIT_PER_MINUTE`). If a key goes over the limit, the service returns a `429`
  with `Retry-After`.

### `POST /promokit/regenerate`

Generate one asset again. You can add an optional free-text steering hint. The service does not
rebuild the other assets.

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

The value of `asset` is one of `social` | `poster` | `landing` | `email`. The response is that
single asset object. It has the same shape as its slot in the response above.

### Errors

| Status | When |
|---|---|
| `400` | Validation error. The body is structured: `{ "error": "validation_error", "details": [...] }` |
| `401` | The API key is not present or is not valid |
| `429` | The key is over its rate limit. The response has a `Retry-After` header. This header gives the number of seconds to wait. |

The failure of one asset is **not** an error at the HTTP level. It comes back as a `200` with
`status: "error"` on that slot. A total provider outage also gives a `200`. In that case, each
provider-backed slot reports `status: "error"`. The deterministic slots still return usable
output. Thus callers find an outage from the per-asset `status` fields, not from the HTTP status
([architecture §11](docs/promo-kit-architecture.md#11-failure-handling)).

#### Input bounds

Each free-text field has a length limit. `platforms` is an allowlist. Thus an oversize or unknown
value gives a structured `400`. It never gives a `500`. The service never builds a prompt from a
megabyte of input.

The limits are configuration. For the defaults, see [Configuration](#configuration).

| Field | Bound |
|---|---|
| `event.title` | `PROMOKIT_MAX_TITLE_CHARS` |
| `event.description` | `PROMOKIT_MAX_DESCRIPTION_CHARS` |
| `event.imageUrl` · `category` · `eventDate` · `venue` · `price` · `ticketUrl` | `PROMOKIT_MAX_SHORT_FIELD_CHARS` for each field |
| `options.tweakHint` | `PROMOKIT_MAX_HINT_CHARS` |
| `options.platforms` | Only `instagram` and `x`. A maximum of `PROMOKIT_MAX_PLATFORMS` entries. |
| `options.brandVoiceExamples` | A maximum of `PROMOKIT_MAX_BRAND_VOICE_EXAMPLES` entries. Each entry has a maximum of `PROMOKIT_MAX_BRAND_VOICE_CHARS`. |

---

## Configuration

The service reads all settings from environment variables with the `PROMOKIT_` prefix. It can also
read them from a local `.env` file. The provider, model, timeouts, platform list, bounds, and
template paths are configuration, not code. **The tables in this section are the single source of
truth for the defaults.** [`docs/deployment.md`](docs/deployment.md) tells what each setting
means in a deployment. It does not repeat the defaults.

### Secrets

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_API_KEY` | *(empty: the service rejects all requests)* | The key that clients send as a bearer token |
| `PROMOKIT_ANTHROPIC_API_KEY` | *(empty)* | The Anthropic provider key. It stays on the server only. |

### Provider and generation

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_PROVIDER` | `anthropic` | `anthropic` \| `cassette` (offline replay) \| `stub` |
| `PROMOKIT_MODEL` | `claude-sonnet-4-6` | Pinned model. It is fixed because the evals must be reproducible. |
| `PROMOKIT_TEMPERATURE` | `0.0` | Fixed low temperature, for the same reason |
| `PROMOKIT_MAX_TOKENS` | `4096` | Token cap for each completion. It must be large enough for three Instagram captions. |
| `PROMOKIT_ASSET_TIMEOUT_SECONDS` | `45.0` | Timeout for each generator. Fail-soft depends on it. The value comes from [`docs/latency-baseline.md`](docs/latency-baseline.md). |
| `PROMOKIT_PROVIDER_MAX_RETRIES` | `1` | Number of retries after a provider error. It is limited so that it fits in the per-asset timeout (architecture §11). |
| `PROMOKIT_PROVIDER_TIMEOUT_SECONDS` | `35.0` | Request timeout for each provider attempt. It is more than the slowest measured completion and less than the asset budget. |
| `PROMOKIT_PLATFORMS` | `["instagram","x"]` | Default list of social platforms |

### Bounds on untrusted input

Architecture §10 requires that the service validates input and limits its length before it builds
a prompt. Each cap is much higher than the maximum values in the golden set. Thus the caps have no
effect on real events. If a value is more than its cap, the result is a structured `400` (EV-6,
FR-10).

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_MAX_TITLE_CHARS` | `300` | Cap on `event.title` |
| `PROMOKIT_MAX_DESCRIPTION_CHARS` | `5000` | Cap on `event.description` |
| `PROMOKIT_MAX_SHORT_FIELD_CHARS` | `512` | Cap on each of `imageUrl`, `category`, `eventDate`, `venue`, `price`, `ticketUrl` |
| `PROMOKIT_MAX_HINT_CHARS` | `500` | Cap on the steering `tweakHint` of `regenerate` |
| `PROMOKIT_MAX_PLATFORMS` | `2` | Maximum number of entries in `options.platforms`. Each entry is one LLM call. |
| `PROMOKIT_MAX_BRAND_VOICE_EXAMPLES` | `10` | Maximum number of brand-voice entries. Each URL is one outbound fetch. |
| `PROMOKIT_MAX_BRAND_VOICE_CHARS` | `5000` | Cap on one brand-voice snippet, pasted or fetched |
| `PROMOKIT_BRAND_VOICE_FETCH_TIMEOUT_SECONDS` | `5.0` | Fetch timeout for each URL. It also limits the time that the poster waits for its image. |
| `PROMOKIT_BRAND_VOICE_MAX_BYTES` | `1000000` | Byte cap on the body of a fetched brand-voice link |
| `PROMOKIT_BRAND_VOICE_ALLOW_PRIVATE_HOSTS` | `false` | WARNING: Keep this value at `false`. The value `false` blocks private, loopback, and link-local targets for brand-voice links and for `event.imageUrl` (SSRF). |
| `PROMOKIT_POSTER_IMAGE_MAX_BYTES` | `8000000` | Byte cap on the fetched `event.imageUrl`. It is large enough for a real 1080×1350 hero image. |

### Runtime, limits and observability

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_RATE_LIMIT_PER_MINUTE` | `60` | Requests for each API key in a sliding 60s window. Over this limit, the service returns `429`. The service counts **in process**, so the limit applies to each instance. A value of `0` or less admits no requests. |
| `PROMOKIT_MAX_CONCURRENT_RENDERS` | `2` | Maximum number of poster renders at the same time. Chromium uses about 300MB for each concurrent render. Thus this setting makes peak memory a function of the configuration. |
| `PROMOKIT_LOG_LEVEL` | `INFO` | Level for the structured logger |
| `PROMOKIT_LOG_JSON` | `true` | JSON lines in production. The value `false` gives readable console output for local use. |

### Asset resources

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_POSTER_TEMPLATE_DIR` | `templates/poster` | The selectable poster templates (`*.html`). Set this value explicitly in the image, because the fallback is a path in the repo layout. |
| `PROMOKIT_EMAIL_TEMPLATE_DIR` | `templates/email` | The email wrapper template (`default.html`). Set this value explicitly in the image, for the same reason. |
| `PROMOKIT_CASSETTE_DIR` | `tests/eval/cassettes` | Recorded LLM responses for offline tests |

Two more flags are plain environment switches, not settings:

| Variable | Purpose |
|---|---|
| `PROMOKIT_LANDING_POLISH` | Turns on LLM polish of the landing body copy. It is off by default. The deterministic base path always works. If the polish fails for any reason, the service uses the base path. |
| `PROMOKIT_RECORD` | Records LLM cassettes and does not replay them. It requires a real provider key. CAUTION: It makes **live, billed** calls. Never set it in CI. The CI workflow sets it to an empty value and asserts that it is empty. |
| `PROMOKIT_QUALITY` | Turns on the Layer 2 quality evals (`tests/quality/`). If it is not set, each test there skips. CAUTION: It makes **live, billed** judge calls. Only `make test-quality` sets it. |

---

## Quality gates

```bash
make check        # lint + type-check + unit/integration tests — must pass before every commit
make test-eval    # Layer 1 deterministic evals over the golden set — must pass before every PR
make test-quality # Layer 2 rubric evals — LIVE AND BILLED, run by hand before a prompt change
```

`make check` is the hard pre-commit gate. `make test-eval` is the pre-PR gate for each change to a
prompt, generator, response schema, or provider adapter. It is not in `make check` because it runs
the full pipeline and is slower.

Other targets are:

- `make lint`
- `make typecheck`
- `make test`
- `make test-unit`
- `make fix`
- `make docker-build`
- `make docker-run`

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) also runs both gates on Python 3.12.
Python 3.12 is the interpreter of the container. CI also builds the image. `make test-eval` runs
on pull requests that change a generator, a provider, the schema, a template, or the eval suite.

### Layer 1 evals

A frozen golden set of 18 representative events goes through the full pipeline. The golden set is
in `tests/eval/golden/events.json`. It contains these types of events:

- Events with short copy and events with long copy
- Events without some of the optional fields
- Events with unicode
- Events with characters that are significant in markup

Each assertion is objective and code-checkable. No human or model judgment is necessary
([requirements §12](docs/promo-kit-requirements.md#12-evaluation)).

| Eval | Asserts |
|---|---|
| **EV-1** Structured output | One request returns all four slots. Each slot has well-formed fields that you can address individually. |
| **EV-2** Social sizing | Instagram ≤ 2,200 chars / ≤ 30 hashtags; X ≤ 280 chars |
| **EV-3** Landing JSON-LD | A valid schema.org `Event` with `name`, `startDate`, and `location` |
| **EV-4** Email contract | A subject, a parseable HTML body, and an unsubscribe placeholder |
| **EV-5** Poster render | 1080×1350 and not empty. The text does not clip or overflow. |
| **EV-6** Input validation | Malformed requests return a structured `400`, never a `500` |
| **EV-7** Partial results | If the test forces one generator to fail, the other three still return |
| **EV-8** Fact grounding | Input facts appear verbatim. The service invents no price, date, or year. |

Requirements §12 describes Layer 3 (production metrics). Layer 3 needs the host to report usage
back. It is not part of a gate here.

### Layer 2 quality evals

`tests/quality/` implements **EV-10** (copy quality) and **EV-11** (regeneration steering). These
evals use a pairwise LLM-as-judge over the same golden set. The judge states a preference.
Deterministic code in `gate.py` owns every threshold and the pass/fail decision.

Run `make test-quality` by hand before you ship a change to one of these items:

- A prompt
- The authoring logic of a generator
- The pinned model

Requirements §12 records this trigger for this layer.

CAUTION: This layer is **live and billed**. This is because the judge reads a (baseline, candidate)
pair that no cassette contains.

Two guards make sure that each billed run is deliberate:

1. The layer is outside `tests/eval/`. Thus `make check` and `make test-eval` cannot reach it.
2. Each test skips if `PROMOKIT_QUALITY=1` is not set.

The two halves on each side of the judge are free. `make eval-baseline` captures the accepted
baseline. It replays the committed cassettes and needs no key and no network.

**EV-9** (brand-voice fit) is not implemented. It scores output against the example posts that the
host supplies, and the golden set has no example posts. See
[`docs/production-checklist.md`](docs/production-checklist.md).

### Offline testing

The suite runs offline. It never calls a live model. Tests that check content replay cassettes. A
cassette is a real response that was recorded one time against the pinned model at fixed
temperature. The cassettes are committed under `tests/eval/cassettes/<asset>/`.

If a cassette is not present, the test stops with a hard error. This error is deliberate because
it shows prompt drift. Replay never uses the network as a fallback. Tests use `StubLLMProvider`
only where the LLM content is not relevant, for example fail-soft and contract shape.

Record the cassettes one time, on a machine that has a provider key. Then commit them.

CAUTION: This command makes live, billed calls to the provider.

```bash
PROMOKIT_RECORD=1 PROMOKIT_ANTHROPIC_API_KEY=sk-ant-... make test-eval
```

EV-2 and EV-4 own the social and email cassettes. They write these cassettes in the record pass.
The cross-asset evals (EV-1, EV-8) and the whole-kit integration test are **replay-only**. They use
the same cassettes again and do not record their own. Thus they give errors in the record pass.
After the record pass, run `make test-eval` again in the usual mode. All tests then replay offline.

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

promo-kit is only a generator. It does **not** do these tasks:

- Persist promo kits
- Post to social networks
- Send email
- Track analytics or conversions
- Manage tenants and billing

These tasks belong to the host (requirements §3, architecture §12).
