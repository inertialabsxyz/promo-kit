# Promo Kit — Architecture

**Project:** promo-kit
**Version:** 0.1 (draft)
**Date:** 2026-07-10
**Companion to:** promo-kit-requirements.md

---

## 1. Overview

promo-kit is a standalone, stateless HTTP service. It accepts the details of an event and generates four marketing assets:

- Social copy.
- A poster image.
- SEO landing-page content.
- An email draft.

promo-kit returns the assets as an editable structured object. The host stores the result, collects edits and approval, and controls publication. promo-kit itself publishes nothing and stores no persistent data (Decision D1 in the requirements).

In the agreed deployment, the host is the separate **promo-tor** service (D5). The ticket system is not the host. promo-tor is specified, but it is not built yet. efimera ticket asks promo-tor to promote an event, and promo-tor calls promo-kit.

promo-tor owns storage and approvals. It publishes to the linked accounts of the user or organisation. It also monitors deadlines and other indicators. Before each publication and each follow-up action, promo-tor asks the efimera ticket user for approval.

The design principles are:

- **Decoupled:** promo-kit uses HTTP only. It has no access to the host database.
- **Draft-first:** a person approves the assets.
- **Fail-soft:** if one asset fails, the request does not fail.
- **Configurable:** providers, prompts, and templates are config.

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

promo-tor is the only caller of promo-kit in this deployment. efimera ticket never calls promo-kit directly. Data goes from promo-kit to efimera ticket only through promo-tor. Other hosts can also call the same API (NFR-1).

In v1, the external dependency is the **LLM provider** (copy + email). In-process templating makes the poster and the landing content. As an option, the LLM helps to write the landing body copy.

---

## 3. Components

**API layer.** This is a FastAPI (Python) HTTP server. It does auth, validation, and routing, and it gives the response its final shape. It has two endpoints (Section 5).

**Orchestrator.** The orchestrator receives a validated event. It sends the event to the four asset generators **in parallel** (fan-out). It collects the results, which include per-asset errors. Then it assembles the promo kit response.

**Asset generators.** Each generator is an independent module. You can call each generator alone for regeneration.

- *Social generator:* It builds a prompt from the event details, the brand-voice examples, and the platform constraints. It calls the LLM. It returns the variants (announce/mid/lastcall) for each platform.
- *Email generator:* The LLM generates a subject and an HTML body. The generator leaves an unsubscribe placeholder. The host or the ESP fills this placeholder.
- *Landing generator:* It makes a meta title, a meta description, and body copy. As an option, the LLM helps with the body copy. It also assembles schema.org `Event` JSON-LD from the event fields.
- *Poster generator:* It renders a template (HTML/CSS → image). It fills the template with the title, the date, and the event image.

**Provider adapters.** These are thin wrappers around the LLM SDK and the image renderer. Because of these wrappers, you can change providers and models through config.

**Config & prompts.** Prompt templates, the platform list, the poster template, and provider/model settings are in configuration, not in code.

**Cross-cutting.** These functions apply to all components:

- Structured logging.
- Metrics: latency per asset, failures, and token usage.
- Auth middleware.

---

## 4. Data flow

1. The host sends `POST /promokit` with the event details. It can also send brand-voice examples and a platform list.
2. The API validates the input. If required fields are missing, the API rejects the request with a structured error.
3. The orchestrator calls the four generators concurrently. Each generator has its own timeout.
4. Each generator returns its asset **or** an error object. No failure stops the batch.
5. The orchestrator assembles the promo kit. Each asset has `status: "ok" | "error"`.
6. The API returns the promo kit JSON. The host stores it and renders editable fields.
7. Optional: Later, the host calls `POST /promokit/regenerate` for one asset with a steering hint.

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
    "price": "string (optional)",
    "ticketUrl": "string (optional)"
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

Partial failure example: one asset object returns `{ "status": "error", "message": "..." }`. Its sibling assets stay `ok`. The overall response is still `200`.

### `POST /promokit/regenerate`

Request:
```json
{
  "asset": "social",
  "event": { "...": "same event shape" },
  "options": { "tweakHint": "more playful, mention free parking" }
}
```

Response: the one regenerated asset object. It has the same shape as its slot above.

### Errors

- `400`: validation error. A required field is missing or invalid, or a value is more than one of the input bounds in §10. The body is structured `{ error, details }`.
- `401`: the API key is missing or invalid.
- `429`: the key is over the per-key rate limit (`Settings.rate_limit_per_minute`). The response has a `Retry-After` header.

There is **no `502`**. A provider failure gives a `200` with `status:"error"` on the affected slots. This is also true for a total outage. §11 gives the final decision on this contract.

### Auth

The caller sends a static API key or a signed token in an `Authorization` header. Provider keys (LLM and image) are on the server only. promo-kit never returns them.

---

## 6. Execution model (sync vs. job)

Generation takes some seconds. promo-kit supports two modes. A config flag selects the mode.

- **Synchronous** (default for v1): The request blocks until all generators finish or time out. This mode is simple and is satisfactory at low volume. We recommend that the host calls it outside its own critical path. For example, the host can use a background job after a user saves an event.
- **Job-based** (optional, for scale and robustness): `POST /promokit` returns `202` and a job id. The host polls `GET /promokit/jobs/:id` or receives a webhook. Add this mode only if synchronous latency becomes a problem.

  NOTE: A job store adds state again. To keep D1, make the job store ephemeral. Do not use a promo-kit database for it.

---

## 7. Asset generation detail

**Social.** The prompt has these parts:

- System instructions.
- Brand-voice few-shot examples.
- The event details.
- Length and format rules for each platform.

The generator returns three variants for the promotion cadence: announce → mid → last-call. The v0 target platforms are **Instagram** (≤ 2,200 chars, ≤ 30 hashtags) and **X** (≤ 280 chars total). The temperature is tuned to give varied copy that stays on-brand.

**Email.** The LLM makes a subject and an HTML body from the event. A template wraps the body with a header and a footer. The template also adds an `{{unsubscribe}}` placeholder, which the host or the ESP replaces. promo-kit never sends email.

**Landing.** The assembly is deterministic:

- The meta title and the meta description come from the title, the category, and the date.
  A generic category (`event`, `other`) is not a specific category. The two fields ignore it.
- The `Event` JSON-LD (name, startDate, location, image, offers) comes from the available fields.
  `offers` has the `price` and, as `url`, the `ticketUrl`. It has only the fields that the event has.
- The body copy comes from the description. As an option, the LLM polishes it.

The output is content, not a hosted page. The host renders it.

**Poster.** A headless browser (Playwright/Chromium) renders an HTML/CSS template to PNG. The template includes the event image, the title, and the date. The v0 default template renders at **1080 × 1350 px (4:5 portrait)**. Thus, it is also a native Instagram in-feed image. You can select from multiple templates with `templateId`. Other sizes, for example 1080×1920 and 1080×1080, are post-v0. CSS variables set the brand colours, fonts, and logo (D4).

---

## 8. Technology choices (Python)

The service uses **Python** for consistency with the other projects of the team (Decision D4). Because promo-kit is decoupled from the Node/JS host (D1, NFR-1), the service language is a free choice.

| Concern | Choice | Rationale |
|---|---|---|
| Runtime / API | Python + FastAPI (ASGI, e.g. uvicorn) | Consistency with the Python stack of the team (D4). It is async-native and makes OpenAPI docs automatically. |
| Async orchestration | `asyncio` (`gather` with per-asset timeouts) | It runs the four generators concurrently (fan-out). Per-asset timeouts support graceful partial results (FR-9, NFR-2). |
| LLM (copy + email) | Anthropic Python SDK (`anthropic` / `AsyncAnthropic`), via adapter | The default provider is Anthropic (NFR-3). You can change the provider. Few-shot examples give the brand voice. |
| Poster rendering | HTML/CSS templates → PNG via Playwright (Chromium) | It supports full modern CSS layout. CSS variables set the theme (D4). Python has no Satori equivalent. |
| Structured data | schema.org `Event` JSON-LD | It makes the event eligible for search engines and aggregators. |
| Validation | Pydantic | Structured input validation gives clean 400 responses. The models are also the response schemas. |
| Config | env + config file (e.g. `pydantic-settings`) | It holds providers, prompts, templates, and platforms. |
| Logging/metrics | `structlog` + a metrics client (e.g. `prometheus-client`) | It records latency per asset, failures, and token usage. |
| Packaging | Docker (bundles the Playwright Chromium runtime) | Independent, portable deployment. |
| Optional job mode | `arq` or Celery (Redis) | Use it only if async operation or scale becomes necessary later. |

promo-kit intentionally does not send email. The host integrates an ESP (Resend, Postmark, or other). promo-kit emits drafts only.

---

## 9. Deployment

promo-kit is a single containerised Python service. It runs FastAPI on an ASGI server, for example uvicorn. You deploy it independently of the host, on its own host, VM, or container platform.

The image bundles the Playwright Chromium runtime for poster rendering. Thus, the image is heavier than a pure-API container (about 300MB for Chromium). This size is acceptable at the event volume of the centre (see D4).

The service scales horizontally. Because it is stateless, any instance can serve any request. The environment supplies the configuration: provider keys, model, API key, and template paths. A health endpoint supports readiness and liveness checks.

If promo-kit returns poster images as URLs and not as inline data, a small object store or CDN bucket is necessary for the rendered posters. If not, return base64 or data, and let the host store them.

---

## 10. Security & compliance

- All endpoints use API-key or token auth. promo-kit rejects unauthenticated calls.
- Provider secrets stay on the server only. They never appear in responses or logs.
- promo-kit treats input as untrusted. It validates the input and limits its length before it makes a prompt.
- promo-kit persists no PII because it is stateless. Where possible, the logs remove event free-text.
- The email output has an unsubscribe placeholder. Thus, the host stays compliant with CAN-SPAM and GDPR when it sends. promo-kit does not send email and holds no recipient lists.

---

## 11. Failure handling

- Each asset has its own timeout. If a generator is slow or fails, only that asset gets `status:"error"`.
- If a provider error occurs, promo-kit retries a small number of times with backoff, within the timeout of the asset. promo-kit passes `Settings.provider_max_retries` (1) and `Settings.provider_timeout_seconds` (35s) explicitly to the provider client. [`latency-baseline.md`](latency-baseline.md) Conclusion 2 derives the size values that keep a retry inside `asset_timeout_seconds` (45s). A first attempt that hangs uses all of the per-attempt timeout. Then no time is left for a retry, and the asset fails soft at 45s. This is correct FR-9 behaviour, not a regression.
- The overall request succeeds (`200`) if the orchestrator runs. **A total upstream outage also gives a `200`.** In that case, each provider-backed asset reports `status:"error"`. The deterministic assets (landing, poster) still return usable output.

  An earlier draft of this section specified `502`. FR-9 is the stronger requirement, and a partial kit is more useful to the host than an error. Thus, fail-soft wins, and the service never returns `502` for a provider failure. Callers find an outage from the per-asset `status` fields, not from the HTTP status. Callers must already read these fields. `tests/integration/test_observability_api.py` pins this behaviour.
- promo-kit logs all failures with a correlation id, so that you can trace them (`observability.log_asset`, called from `orchestrator._run_generator`).

---

## 12. Extensibility

- **New asset types** (for example, a short video script or a printable flyer): Add a generator module and a response slot. The orchestrator fan-out is additive.
- **New platforms:** Add the platform to the platform config. The social prompt adapts.
- **Stateful mode:** If a future host has no storage of its own, add a persistence layer and GET/PATCH/regenerate-by-id. The generators do not change.
- **Direct publishing and promotion monitoring:** These functions belong to the separate **promo-tor** service (requirements D5). promo-tor is specified, but it is not built yet. promo-tor calls promo-kit as a host. These functions are intentionally not in promo-kit, so that the service stays a pure generator. After promo-tor monitors a promotion, it can propose follow-up actions. These actions get to promo-kit only as usual generate or regenerate calls.

---

## 13. Phased delivery

1. **Skeleton:** FastAPI app, auth, validation, orchestrator, and an empty response shape.
2. **Social:** The social generator from end to end. This phase proves the prompt and the response contract.
3. **Email:** This phase uses the LLM layer again and adds the email slot.
4. **Landing:** Deterministic content and JSON-LD.
5. **Poster:** Template render to image. This phase has the most build effort, so it is last.
6. **Regenerate endpoint:** A single-asset re-roll with a hint. This phase can occur at the same time as Social.

You can deploy each phase independently. The response contract is stable from Phase 1. Later phases fill their asset slots.
