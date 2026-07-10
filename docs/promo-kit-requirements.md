# Promo Kit — Requirements

**Project:** promo-kit
**Version:** 0.1 (draft)
**Date:** 2026-07-10
**Owner:** Andy (Forward Deployed Engineer)

---

## 1. Background

A small culture centre runs a custom, self-owned online ticket system (Node/JS). Its staff are time- and labour-constrained, and the real bottleneck is PR/marketing/sales rather than ticketing itself. Today, promoting an event means manually producing social posts, a poster, a web page, and an email — repeated from scratch for every event.

**promo-kit** is a standalone service that takes the basic details of an event and returns a bundle of editable marketing assets ("a promo kit"). It runs independently of the ticket system and is consumed over an HTTP API, so it behaves as a plugin: no coupling to the host system's database or internals.

---

## 2. Goals

- Cut the time staff spend producing per-event marketing assets from hours to minutes.
- Generate consistent, on-brand marketing assets automatically from minimal input.
- Keep the service decoupled and reusable (a plugin any host can call).
- Keep a human in the loop: everything generated is a **draft** to be reviewed, edited, and approved before publishing.

### Non-goals (v1)

- Not a publishing platform — promo-kit generates assets; it does not post to social networks or send emails itself.
- Not an email service provider — it does not own delivery, deliverability, or unsubscribe handling.
- Not a CRM or segmentation engine.
- Not responsible for cold-audience acquisition (press, partnerships) — that stays human.

---

## 3. Scope

### In scope (v1)

- An HTTP API that accepts event details (title, description, image, plus optional fields) and returns a promo kit.
- Four asset types per kit: **social copy** (multi-variant), **poster image**, **SEO landing-page content**, **email draft**.
- Regeneration of a single asset with an optional steering hint.
- Editable output: each asset is a discrete, structured field the host can render in editable form.

### Out of scope (v1)

- Persistent storage of promo kits inside the service (see Decision D1 — host owns storage).
- Direct posting/sending/publishing.
- Analytics and conversion tracking.
- Multi-tenant account management and billing.

---

## 4. Key decisions

**D1 — Stateless service; host owns storage and edits.**
promo-kit generates and returns a promo kit as JSON. The host ticket system stores the draft, renders it for editing, persists edits, and drives publishing. Rationale: simplest, most plugin-like design; no database in the service; edit state lives where the event lives. *(Alternative: a stateful variant persisting kits with GET/PATCH/regenerate endpoints — deferred unless a host without its own storage needs it.)*

**D2 — Draft-and-approve, always.** No asset is auto-published. Protects brand voice and factual accuracy (dates, prices, names) for a small brand.

**D3 — Brand voice via few-shot prompting, not fine-tuning.** A handful of the centre's best past posts are passed into the prompt. Near-zero cost, easy to tune.

---

## 5. Functional requirements

**FR-1 — Generate a promo kit.** Given at minimum a title and description (image and other fields optional), the service returns a promo kit containing all four asset types.

**FR-2 — Social copy.** Produce multiple variants per event — announcement, mid-cycle, and last-call — sized/formatted appropriately per target platform.

**FR-3 — Poster image.** Produce a poster by filling a template with the event's details and image, rendered to an image file/URL.

**FR-4 — SEO landing page.** Produce landing-page content: meta title, meta description, body copy, and schema.org `Event` structured data (JSON-LD) so the event is eligible for search/aggregator pickup.

**FR-5 — Email draft.** Produce a subject line and HTML body suitable for an announcement email.

**FR-6 — Editable output.** Each asset is returned as structured, individually addressable data so the host can present editable fields rather than one opaque blob.

**FR-7 — Regenerate a single asset.** The host can request regeneration of one asset (e.g. just the social copy) with an optional free-text steering hint, without rebuilding the others.

**FR-8 — Brand voice input.** The service accepts optional example posts / a brand-voice profile to steer tone.

**FR-9 — Graceful partial results.** If one asset generator fails, the others still return; the failed asset reports an error status rather than failing the whole request.

**FR-10 — Input validation.** Reject requests missing required fields with a clear, structured error.

---

## 6. Non-functional requirements

**NFR-1 — Decoupled/plugin.** No dependency on the host's database or code; interaction is solely via the documented HTTP API.

**NFR-2 — Asynchronous-friendly.** Generation can take several seconds (LLM + image). The API must not tie up the host's request path — supported via async generation and/or per-asset timeouts. (See architecture for the sync vs. job-based option.)

**NFR-3 — Configurable.** LLM provider/model, prompt templates, poster template, and platform list are configuration, not hard-coded.

**NFR-4 — Observability.** Structured logs and basic metrics (requests, latency per asset, failure rates, token usage/cost).

**NFR-5 — Cost-aware.** Track LLM token usage; costs are expected to be small at the centre's event volume but must be visible.

**NFR-6 — Security.** Authenticated API access (API key/token); no secrets in client-visible responses; provider keys held server-side only.

**NFR-7 — Compliance-ready.** Output supports downstream consent/unsubscribe handling (e.g. email body accommodates an unsubscribe placeholder); the service itself sends nothing.

**NFR-8 — Portability.** Runs as a small containerised Node service, deployable independently of the host.

---

## 7. User stories

- *As centre staff,* when I create an event with a title, description, and image, I want a full set of draft marketing assets generated automatically, so I don't build them by hand.
- *As centre staff,* I want to edit any generated asset before it goes out, so the final wording is mine.
- *As centre staff,* if I don't like the social copy, I want to regenerate just that piece with a hint (e.g. "more playful"), without redoing everything.
- *As the host system,* I want to call one API and store the result myself, so promo-kit stays a stateless plugin I control.
- *As the centre,* I want assets to match our voice, so automation doesn't make us sound generic.

---

## 8. Inputs and outputs (summary)

**Inputs (v1 available today):** title, description, image. **Optional:** category/tags, event date/time, venue, price, target platforms, brand-voice examples.

**Output:** a promo kit object with four asset sections (social, poster, landing, email), each independently editable and each carrying its own status.

---

## 9. Assumptions

- The host system already lets staff give an event a title, description, and image; other fields may be added later.
- The host system provides the review/edit/approve UI and storage (per D1).
- Publishing (posting, emailing) is handled by the host and/or third-party providers, not promo-kit.
- Event volume is low enough that per-request LLM/image cost is negligible.

---

## 10. Open questions

1. Will the event record gain **category/tags** and **date** fields soon? (Improves targeting, landing SEO, and cadence copy.)
2. Which **social platforms** matter most? (Determines copy sizing/format.)
3. Preferred **LLM provider** and any data-handling constraints?
4. Is there an existing **brand style** or set of past posts to seed voice?
5. For the poster: is there an existing **brand template / fonts / logo** to match?

---

## 11. Success metrics

- Reduction in staff time per event to produce marketing assets (target: hours → < 15 minutes of review).
- Share of events that actually get promoted across all channels (expected to rise as effort drops).
- Proportion of generated assets published with only minor edits (proxy for output quality/voice fit).
- Downstream: repeat-attendance and occupancy trends once promotion is consistent (tracked by the host, not promo-kit).
