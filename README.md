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

Requires Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/).

```bash
make install     # dev dependencies + the Playwright Chromium runtime for poster rendering
```

Configure at minimum the client API key and a provider key:

```bash
export PROMOKIT_API_KEY=<the key clients will present>
export PROMOKIT_ANTHROPIC_API_KEY=sk-ant-...
```

Run the service:

```bash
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
- The poster comes back as an inline `data:` URL — promo-kit is stateless and hosts no files, so
  the host stores the PNG.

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

Per-asset failures are **not** errors at the HTTP level: they come back as `200` with
`status: "error"` on that slot.

---

## Configuration

All settings are read from `PROMOKIT_`-prefixed environment variables (or a local `.env`).
Provider, model, timeouts, platform list, and template paths are configuration, not code.

| Variable | Default | Purpose |
|---|---|---|
| `PROMOKIT_API_KEY` | *(empty — rejects all)* | The key clients present as a bearer token |
| `PROMOKIT_ANTHROPIC_API_KEY` | *(empty)* | Anthropic provider key, server-side only |
| `PROMOKIT_PROVIDER` | `anthropic` | `anthropic` \| `cassette` (offline replay) \| `stub` |
| `PROMOKIT_MODEL` | `claude-sonnet-4-6` | Pinned model — fixed for reproducible evals |
| `PROMOKIT_TEMPERATURE` | `0.0` | Fixed low temperature, same reason |
| `PROMOKIT_MAX_TOKENS` | `4096` | Per-completion cap — must hold three Instagram captions |
| `PROMOKIT_ASSET_TIMEOUT_SECONDS` | `45.0` | Per-generator timeout backing fail-soft — sized from `docs/latency-baseline.md` |
| `PROMOKIT_PROVIDER_MAX_RETRIES` | `1` | Provider-error retry budget (architecture §11) — **not read yet**, see below |
| `PROMOKIT_PROVIDER_TIMEOUT_SECONDS` | `35.0` | Per-attempt provider request timeout — **not read yet**, see below |
| `PROMOKIT_PLATFORMS` | `["instagram","x"]` | Default social platform list |
| `PROMOKIT_POSTER_TEMPLATE_DIR` | `templates/poster` | Selectable poster templates (`*.html`) |
| `PROMOKIT_CASSETTE_DIR` | `tests/eval/cassettes` | Recorded LLM responses for offline tests |

`PROMOKIT_PROVIDER_MAX_RETRIES` and `PROMOKIT_PROVIDER_TIMEOUT_SECONDS` are recorded values with no
effect today: `AnthropicProvider` constructs `AsyncAnthropic` without `max_retries` or `timeout`, so
the SDK's own defaults (2 retries, a 600s per-request timeout) are what actually run. Setting either
variable changes nothing until the adapter reads them.

Two further flags are plain environment switches rather than settings:

| Variable | Purpose |
|---|---|
| `PROMOKIT_LANDING_POLISH` | Opt in to LLM polish of landing body copy. Off by default; the deterministic base path always works and the polish degrades back to it on any failure. |
| `PROMOKIT_RECORD` | Record LLM cassettes instead of replaying them. Requires a real provider key. Never set in CI. |

---

## Quality gates

```bash
make check       # lint + type-check + unit/integration tests — must pass before every commit
make test-eval   # Layer 1 deterministic evals over the golden set — must pass before every PR
```

`make check` is the hard pre-commit gate. `make test-eval` is the pre-PR gate for any change to a
prompt, generator, response schema, or provider adapter; it is kept out of `make check` because it
drives the full pipeline and is slower. Other targets: `make lint`, `make typecheck`, `make test`,
`make test-unit`, `make fix`.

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

Layers 2 (rubric-based LLM-as-judge) and 3 (production metrics) are described in requirements §12
and are not part of the CI gate.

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
  app.py            FastAPI app — both endpoints, structured 400s
  auth.py           bearer API-key dependency (fails closed)
  config.py         PROMOKIT_* settings
  orchestrator.py   concurrent fan-out, per-asset timeouts, fail-soft assembly
  brandvoice.py     brand-voice examples: pasted text or fetched links (FR-8)
  generators/       social · poster · landing · email, behind a frozen interface + registry
  providers/        LLMProvider protocol; Anthropic, cassette replay, and stub adapters
templates/          poster and email HTML/CSS templates (themed via CSS variables)
tests/              unit · integration · eval (golden set + cassettes)
docs/               requirements and architecture
```

---

## Deliberately out of scope

promo-kit is a pure generator. It does **not** persist promo kits, post to social networks, send
email, track analytics or conversions, or manage tenants and billing. Those belong to the host
(requirements §3, architecture §12).
