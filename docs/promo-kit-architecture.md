# Promo Kit — Architecture

**Project:** promo-kit
**Version:** 0.1 (draft)
**Date:** 2026-07-10
**Companion to:** promo-kit-requirements.md

---

## 1. Overview

promo-kit is a standalone, stateless HTTP service. It accepts an event's details, generates four marketing assets (social copy, poster image, SEO landing-page content, email draft), and returns them as an editable structured object. The host stores the result, collects edits and approval, and drives publishing. promo-kit itself publishes nothing and stores nothing persistent (per Decision D1 in the requirements).

In the agreed deployment the host is the separate **promo-tor** service (D5; specified, not yet built), not the ticket system: efimera ticket asks promo-tor to promote an event, and promo-tor calls promo-kit. promo-tor owns storage, approvals, publishing to the user/organisation's linked accounts, and monitoring of deadlines and other indicators — and asks the efimera ticket user for approval before every publish and every follow-up action.

Design principles: **decoupled** (HTTP only, no host DB access), **draft-first** (human approves), **fail-soft** (one asset failing doesn't sink the request), and **configurable** (providers, prompts, templates are config).

---

## 2. System context

```
┌───────────────────────┐   promote event    ┌───────────────────────┐  HTTP (POST /promokit)  ┌────────────────────────┐
│    efimera ticket     │  ───────────────►  │      promo-tor        │  ────────────────────►  │      promo-kit         │
│  (Node/JS, self-owned)│                    │  (stateful service)   │                         │   (stateless service)  │
│                       │  ◄───────────────  │                       │  ◄────────────────────  │                        │
│  - stores event       │  drafts, proposed  │  - stores promo kit   │     promo kit (JSON)    │  - orchestrates        │
│  - user feedback      │  actions           │  - approvals          │                         │    asset generators    │
│  - user approval      │                    │  - publishing to      │                         │  - no persistence      │
│                       │  ───────────────►  │    linked accounts    │                         │                        │
│                       │  feedback,         │  - monitors deadlines │                         │                        │
│                       │  approval          │    and indicators     │                         │                        │
└───────────────────────┘                    └───────────────────────┘                         └────────────┬───────────┘
                                                                                                            │
                                                                            ┌───────────────────────────────┼───────────────────────────┐
                                                                            ▼                ▼               ▼                            ▼
                                                                       LLM provider     Image render     (templating)                 (templating)
                                                                       (copy + email)   (poster)         landing content              — all in-process
```

promo-tor is the only caller of promo-kit in this deployment; efimera ticket never calls it directly, and nothing flows from promo-kit back to efimera ticket except through promo-tor. Any other host may still call the same API (NFR-1).

External dependency in v1 is the **LLM provider** (copy + email). Poster and landing content are produced by in-process templating (LLM optionally assists landing body copy).

---

## 3. Components

**API layer.** FastAPI (Python) HTTP server. Handles auth, validation, routing, and response shaping. Two endpoints (Section 5).

**Orchestrator.** Receives a validated event, fans out to the four asset generators **in parallel**, collects results (including per-asset errors), and assembles the promo kit response.

**Asset generators** (independent modules, each individually invokable for regeneration):

- *Social generator* — builds a prompt (event details + brand-voice examples + platform constraints), calls the LLM, returns variants (announce/mid/lastcall) per platform.
- *Email generator* — LLM-generated subject + HTML body; leaves an unsubscribe placeholder for the host/ESP to fill.
- *Landing generator* — meta title/description, body copy (optionally LLM-assisted), and schema.org `Event` JSON-LD assembled from event fields.
- *Poster generator* — renders a template (HTML/CSS → image) filled with title, date, and the event image.

**Provider adapters.** Thin wrappers around the LLM SDK and the image renderer so providers/models are swappable via config.

**Config & prompts.** Prompt templates, platform list, poster template, and provider/model settings live in configuration, not code.

**Cross-cutting.** Structured logging, metrics (latency/asset, failures, token usage), and auth middleware.

---

## 4. Data flow

1. Host `POST /promokit` with event details (+ optional brand-voice examples, platform list).
2. API validates input; rejects with structured error if required fields missing.
3. Orchestrator invokes the four generators concurrently, each with its own timeout.
4. Each generator returns its asset **or** an error object; nothing aborts the batch.
5. Orchestrator assembles the promo kit (each asset carries `status: "ok" | "error"`).
6. API returns the promo kit JSON. Host stores it and renders editable fields.
7. (Optional) Host later calls `POST /promokit/regenerate` for a single asset with a steering hint.

---

## 5. API design

### `POST /promokit`

Request:
```json
{
  "event": {
    "title": "string (required)",
    "description": "string (required)",
    "imageUrl": "string (optional)",
    "category": "string (optional)",
    "eventDate": "ISO 8601 (optional)",
    "venue": "string (optional)",
    "price": "string (optional)"
  },
  "options": {
    "platforms": ["instagram", "x"],
    "brandVoiceExamples": ["past post 1", "past post 2"]
  }
}
```

Response `200`:
```json
{
  "generatedAt": "ISO 8601",
  "assets": {
    "social": {
      "status": "ok",
      "variants": [
        { "variant": "announce",  "platform": "instagram", "text": "..." },
        { "variant": "mid",       "platform": "instagram", "text": "..." },
        { "variant": "lastcall",  "platform": "x",         "text": "..." }
      ]
    },
    "poster":  { "status": "ok", "imageUrl": "https://.../poster.png", "templateId": "default" },
    "landing": { "status": "ok", "metaTitle": "...", "metaDescription": "...", "bodyHtml": "...", "jsonLd": { } },
    "email":   { "status": "ok", "subject": "...", "bodyHtml": "..." }
  }
}
```

Partial failure example: an asset object returns `{ "status": "error", "message": "..." }` while siblings remain `ok`. The overall response is still `200`.

### `POST /promokit/regenerate`

Request:
```json
{
  "asset": "social",
  "event": { "...": "same event shape" },
  "options": { "tweakHint": "more playful, mention free parking" }
}
```

Response: the single regenerated asset object (same shape as its slot above).

### Errors

- `400` — validation error (missing/invalid required fields, or a value over one of the input bounds in §10), structured `{ error, details }`.
- `401` — missing/invalid API key.
- `429` — over the per-key rate limit (`Settings.rate_limit_per_minute`), with a `Retry-After` header.

There is **no `502`**: a provider failure — including a total outage — is a `200` with `status:"error"` on the affected slots. See §11, which settles that contract.

### Auth

Static API key or signed token in an `Authorization` header. Provider (LLM/image) keys are server-side only and never returned.

---

## 6. Execution model (sync vs. job)

Generation takes seconds. Two supported modes (config/flag):

- **Synchronous** (default for v1): the request blocks until all generators finish or time out. Simple; fine at low volume. Host should call it off its own critical path (e.g. background job when an event is saved).
- **Job-based** (optional, for scale/robustness): `POST /promokit` returns `202` + a job id; host polls `GET /promokit/jobs/:id` or receives a webhook. Introduce only if synchronous latency becomes a problem. *(Note: a job store reintroduces state — keep it ephemeral, not a promo-kit database, to preserve D1.)*

---

## 7. Asset generation detail

**Social.** Prompt = system instructions + brand-voice few-shot + event details + per-platform length/format rules. Returns three variants aimed at the promotion cadence (announce → mid → last-call). Target platforms for v0 are **Instagram** (≤ 2,200 chars, ≤ 30 hashtags) and **X** (≤ 280 chars total). Temperature tuned for varied but on-brand copy.

**Email.** LLM produces subject + HTML body from the event; template wraps it with header/footer and an `{{unsubscribe}}` placeholder the host/ESP replaces. promo-kit never sends.

**Landing.** Deterministic assembly: meta title/description from title + category + date; `Event` JSON-LD (name, startDate, location, image, offers) from available fields; body copy from the description, optionally polished by the LLM. Output is content, not a hosted page — the host renders it.

**Poster.** HTML/CSS template rendered to PNG via a headless browser (Playwright/Chromium). Template pulls in the event image, title, and date. The v0 default template renders at **1080 × 1350 px (4:5 portrait)** so it doubles as a native Instagram in-feed image. Multiple templates selectable by `templateId` (other sizes such as 1080×1920 and 1080×1080 are post-v0); brand colours/fonts/logo configured via CSS variables (per D4).

---

## 8. Technology choices (Python)

The service is built in **Python** for consistency with the team's other projects (per Decision D4). Because promo-kit is decoupled from the Node/JS host (D1, NFR-1), the service language is a free choice.

| Concern | Choice | Rationale |
|---|---|---|
| Runtime / API | Python + FastAPI (ASGI, e.g. uvicorn) | Consistency with team's Python stack (D4); async-native, auto OpenAPI docs. |
| Async orchestration | `asyncio` (`gather` with per-asset timeouts) | Fan out the four generators concurrently; per-asset timeouts back graceful partial results (FR-9, NFR-2). |
| LLM (copy + email) | Anthropic Python SDK (`anthropic` / `AsyncAnthropic`), via adapter | Default provider Anthropic (NFR-3); swappable; few-shot voice. |
| Poster rendering | HTML/CSS templates → PNG via Playwright (Chromium) | Full modern-CSS layout + theming via CSS variables (D4); no Satori equivalent in Python. |
| Structured data | schema.org `Event` JSON-LD | Search/aggregator eligibility. |
| Validation | Pydantic | Structured input validation → clean 400s; models double as response schemas. |
| Config | env + config file (e.g. `pydantic-settings`) | Providers, prompts, templates, platforms. |
| Logging/metrics | `structlog` + a metrics client (e.g. `prometheus-client`) | Latency/asset, failures, token usage. |
| Packaging | Docker (bundles the Playwright Chromium runtime) | Independent, portable deploy. |
| Optional job mode | `arq` or Celery (Redis) | Only if async/scale needed later. |

Email **sending** is deliberately absent — the host integrates an ESP (Resend/Postmark/etc.). promo-kit emits drafts only.

---

## 9. Deployment

Single containerised Python service (FastAPI on an ASGI server such as uvicorn), deployed independently of the host (its own host/VM/container platform). The image bundles the Playwright Chromium runtime used for poster rendering, so it is heavier than a pure-API container (~300MB for Chromium) — acceptable at the centre's event volume (see D4). Horizontally scalable — stateless, so any instance can serve any request. Configuration via environment (provider keys, model, API key, template paths). Health endpoint for readiness/liveness. If poster images are returned as URLs rather than inline data, a small object store/CDN bucket is needed to host rendered posters; otherwise return base64/data and let the host store them.

---

## 10. Security & compliance

- API-key/token auth on all endpoints; reject unauthenticated calls.
- Provider secrets server-side only; never echoed in responses or logs.
- Input treated as untrusted; validated and length-bounded before prompting.
- No PII persisted (stateless); logs scrub event free-text where feasible.
- Email output carries an unsubscribe placeholder so the host stays CAN-SPAM/GDPR-compliant on send; promo-kit does not send and holds no recipient lists.

---

## 11. Failure handling

- Per-asset timeouts; a slow/failing generator yields `status:"error"` for that asset only.
- Provider errors retried with backoff a small number of times within the asset's timeout. `Settings.provider_max_retries` (1) and `Settings.provider_timeout_seconds` (35s) are passed explicitly to the provider client; the sizing that keeps a retry inside `asset_timeout_seconds` (45s) is derived in [`latency-baseline.md`](latency-baseline.md) Conclusion 2. A hung first attempt burns the whole per-attempt timeout and leaves no room for a retry, so the asset fails soft at 45s — correct FR-9 behaviour, not a regression.
- Overall request succeeds (`200`) as long as the orchestrator runs. **A total upstream outage is also a `200`**, with every provider-backed asset reporting `status:"error"` and the deterministic assets (landing, poster) still returning usable output. An earlier draft of this section specified `502`; FR-9 is the stronger requirement and a partial kit is more useful to the host than an error, so fail-soft wins and the service never returns `502` for a provider failure. Callers detect an outage from the per-asset `status` fields, which they must already read, rather than from the HTTP status. Pinned by `tests/integration/test_observability_api.py`.
- All failures logged with correlation id for tracing (`observability.log_asset`, called from `orchestrator._run_generator`).

---

## 12. Extensibility

- **New asset types** (e.g. short video script, printable flyer): add a generator module + a response slot; orchestrator fan-out is additive.
- **New platforms:** add to the platform config; social prompt adapts.
- **Stateful mode:** if a future host lacks its own storage, add a persistence layer + GET/PATCH/regenerate-by-id without changing the generators.
- **Direct publishing and promotion monitoring:** assigned to the separate **promo-tor** service (requirements D5; specified, not yet built), which calls promo-kit as a host; intentionally kept out of promo-kit so the service stays a pure generator. Follow-up actions promo-tor proposes after monitoring reach promo-kit only as ordinary generate/regenerate calls.

---

## 13. Phased delivery

1. **Skeleton** — FastAPI app, auth, validation, orchestrator, empty response shape.
2. **Social** — social generator end-to-end (proves prompt + response contract).
3. **Email** — reuses LLM layer; adds email slot.
4. **Landing** — deterministic content + JSON-LD.
5. **Poster** — template rendering to image (most build effort; last).
6. **Regenerate endpoint** — single-asset re-roll with hint (can land alongside Social).

Each phase is independently deployable; the response contract is stable from Phase 1, with later assets filling their slots.
