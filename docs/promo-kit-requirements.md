# Promo Kit — Requirements

**Project:** promo-kit
**Version:** 0.1 (draft)
**Date:** 2026-07-10
**Owner:** Andy (Forward Deployed Engineer)

---

## 1. Background

A small culture centre runs a custom, self-owned online ticket system (Node/JS). Its staff are time- and labour-constrained, and the real bottleneck is PR/marketing/sales rather than ticketing itself. Today, promoting an event means manually producing social posts, a poster, a web page, and an email — repeated from scratch for every event.

**promo-kit** is a standalone service that takes the basic details of an event and returns a bundle of editable marketing assets ("a promo kit"). It runs independently of the ticket system and is consumed over an HTTP API, so it behaves as a plugin: no coupling to the host system's database or internals.

In the agreed deployment the ticket system (**efimera ticket**) does not call promo-kit directly. It asks the separate **promo-tor** service to promote an event, and promo-tor is the host that calls promo-kit (see D5). Throughout this document "the host" means whichever system calls the API — promo-tor in that deployment.

---

## 2. Goals

- Cut the time staff spend producing per-event marketing assets from hours to minutes.
- Generate consistent, on-brand marketing assets automatically from minimal input.
- Keep the service decoupled and reusable (a plugin any host can call).
- Keep a human in the loop: everything generated is a **draft** to be reviewed, edited, and approved before publishing.

### Non-goals (v1)

- Not a publishing platform — promo-kit generates assets; it does not post to social networks or send emails itself. Publishing is the job of the separate **promo-tor** service (see D5).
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
- Direct posting/sending/publishing (handled by promo-tor — see D5).
- Analytics and conversion tracking.
- Multi-tenant account management and billing.

---

## 4. Key decisions

**D1 — Stateless service; host owns storage and edits.**
promo-kit generates and returns a promo kit as JSON. The host stores the draft, persists edits, and drives publishing; in the agreed deployment that host is promo-tor, with review and approval coming from the efimera ticket user (D5). Rationale: simplest, most plugin-like design; no database in the service; edit state lives where the event lives. *(Alternative: a stateful variant persisting kits with GET/PATCH/regenerate endpoints — deferred unless a host without its own storage needs it.)*

**D2 — Draft-and-approve, always.** No asset is auto-published. Protects brand voice and factual accuracy (dates, prices, names) for a small brand.

**D3 — Brand voice via few-shot prompting, not fine-tuning.** A handful of the centre's best past posts are passed into the prompt. Near-zero cost, easy to tune.

**D4 — Python stack; posters via headless-browser CSS templates.** The service is built in **Python** for consistency with the team's other projects. Because promo-kit is decoupled from the Node/JS host (D1, NFR-1), the service language is a free choice. Posters (FR-3) are authored as **HTML+CSS templates** and rasterised with a **headless browser (Playwright for Python)** — this gives full modern-CSS layout, free text wrapping/overflow handling for variable-length event copy, and theming via CSS variables (colours, fonts, logo). *(Alternative considered: Node + Satori for a browserless, ~100ms, no-Chromium render. Rejected to keep a single Python stack; the cost is shipping Chromium in the container and ~1–2s per render, acceptable at the centre's event volume.)*

**D5 — Publishing lives in a separate service, promo-tor; promo-kit stays a pure generator.** Automated, scheduled publishing of approved assets — to social channels, an email provider and a hosted landing page — is assigned to **promo-tor** ([`inertialabsxyz/promo-tor`](https://github.com/inertialabsxyz/promo-tor), private; requirements agreed, not yet built), a separate stateful service that calls promo-kit over this HTTP API like any other host. promo-tor owns storage, approvals (each bound to a hash of the exact content approved), scheduling, channel credentials and publishing; promo-kit's D1 (stateless) and D2 (draft-and-approve) are unchanged — promo-tor automates only the *carrying out* of an approval, never the granting of one, and publishes only content a human has approved. Rationale: publishing needs a database, a scheduler, retries, idempotency and OAuth credentials, none of which belong in a stateless, eval-gated generator. *(Alternative considered: a publishing module inside promo-kit — rejected; it would break D1 and couple promo-kit's release cycle to publishing concerns.)*

The agreed flow, end to end:

1. **efimera ticket** requests promo-tor to promote one of its events.
2. **promo-tor** captures the event and posts it to promo-kit (`POST /promokit`) to generate the promotional assets. promo-tor is promo-kit's only caller in this deployment; efimera ticket never calls promo-kit directly.
3. promo-tor gets feedback on the drafts from the efimera ticket user and, with that user's approval, posts the content to the accounts linked for the user/organisation.
4. promo-tor monitors deadlines and other indicators and decides whether an action is needed to improve the promotion — always asking the efimera ticket user for approval before acting.

Step 4 widens promo-tor's remit from carrying out a schedule to proposing changes to it, but not its authority: a proposed action is a draft like any other, and D2 applies to it unchanged. Monitoring, like publishing, is stateful and lives entirely in promo-tor; promo-kit's part in it is limited to generating or regenerating assets (FR-7) when promo-tor asks.

---

## 5. Functional requirements

**FR-1 — Generate a promo kit.** Given at minimum a title and description (image and other fields optional), the service returns a promo kit containing all four asset types.

**FR-2 — Social copy.** Produce multiple variants per event — announcement, mid-cycle, and last-call — sized/formatted appropriately per target platform. Target platforms for v0 are **Instagram** and **X**. Per-platform hard limits (enforced by EV-2): **Instagram** — caption ≤ 2,200 characters and ≤ 30 hashtags; **X** — ≤ 280 characters total, with hashtags and links counting toward that budget (v0 targets the free-tier 280 limit; Premium long-posts are out of scope).

**FR-3 — Poster image.** Produce a poster by filling a template with the event's details and image, rendered to an image file/URL. The centre has no existing brand template, so promo-kit ships a **set of built-in poster templates** the user can select and configure (colours, fonts, logo) rather than matching a pre-existing design. Templates are authored as **HTML+CSS** and rendered to an image via a **headless browser (Playwright for Python)**; per-template styling is exposed as CSS variables (see D4). The v0 default template renders at **1080 × 1350 px (4:5 portrait)** — the tallest in-feed Instagram ratio, so the poster doubles as a native social image. Other sizes (1080×1920 Stories, 1080×1080 square) are supported later via `templateId` but are out of scope for v0.

**FR-3a — Generated hero artwork.** A host-supplied image is optional, and the poster must not fall back to one identical hero for every event it promotes. When no usable image is available — none supplied, the URL refused by the address policy, or the image not loaded within the bounded wait — the hero is **artwork generated from the event itself**, and the poster's palette (the template's CSS variables) is derived alongside it. The artwork is **deterministic**: the same event yields byte-identical artwork in any process, and re-rendering after an edit to a field the artwork does not derive from leaves it unchanged (§12). It is produced **offline** — no image model, no stock-photo API, no network call — and derives from the event's own details only, inventing nothing and placing no event text in the artwork (D2). A host-supplied image still wins whenever it loads: the artwork is the layer beneath it, not a replacement for it. *(EV-5 additionally asserts that no two events in the golden set render the same hero.)*

**FR-4 — SEO landing page.** Produce landing-page content: meta title, meta description, body copy, and schema.org `Event` structured data (JSON-LD) so the event is eligible for search/aggregator pickup.

**FR-5 — Email draft.** Produce a subject line and HTML body suitable for an announcement email.

**FR-6 — Editable output.** Each asset is returned as structured, individually addressable data so the host can present editable fields rather than one opaque blob.

**FR-7 — Regenerate a single asset.** The host can request regeneration of one asset (e.g. just the social copy) with an optional free-text steering hint, without rebuilding the others.

**FR-8 — Brand voice input.** The service accepts an optional brand-voice profile to steer tone, supplied either as **pasted example posts** or as **links** the service fetches and extracts text from. Pasted text is the reliable base path; link-fetching is an opt-in convenience that degrades gracefully if a URL is unreachable (see FR-9).

**FR-9 — Graceful partial results.** If one asset generator fails, the others still return; the failed asset reports an error status rather than failing the whole request.

**FR-10 — Input validation.** Reject requests missing required fields with a clear, structured error.

---

## 6. Non-functional requirements

**NFR-1 — Decoupled/plugin.** No dependency on the host's database or code; interaction is solely via the documented HTTP API.

**NFR-2 — Asynchronous-friendly.** Generation can take several seconds (LLM + image). The API must not tie up the host's request path — supported via async generation and/or per-asset timeouts. (See architecture for the sync vs. job-based option.)

**NFR-3 — Configurable.** LLM provider/model, prompt templates, poster template, and platform list are configuration, not hard-coded. Default provider for v0 is **Anthropic**; the platform list defaults to Instagram and X.

**NFR-4 — Observability.** Structured logs and basic metrics (requests, latency per asset, failure rates, token usage/cost).

**NFR-5 — Cost-aware.** Track LLM token usage; costs are expected to be small at the centre's event volume but must be visible.

**NFR-6 — Security.** Authenticated API access (API key/token); no secrets in client-visible responses; provider keys held server-side only.

**NFR-7 — Compliance-ready.** Output supports downstream consent/unsubscribe handling (e.g. email body accommodates an unsubscribe placeholder); the service itself sends nothing.

**NFR-8 — Portability.** Runs as a small containerised **Python** service (per D4), deployable independently of the host. The container bundles the Playwright Chromium runtime used for poster rendering.

---

## 7. User stories

- *As centre staff,* when I create an event with a title, description, and image, I want a full set of draft marketing assets generated automatically, so I don't build them by hand.
- *As centre staff,* I want to edit any generated asset before it goes out, so the final wording is mine.
- *As centre staff,* if I don't like the social copy, I want to regenerate just that piece with a hint (e.g. "more playful"), without redoing everything.
- *As the host system,* I want to call one API and store the result myself, so promo-kit stays a stateless plugin I control.
- *As the centre,* I want assets to match our voice, so automation doesn't make us sound generic.

---

## 8. Inputs and outputs (summary)

**Inputs (v0):** title, description, image, **category/tags**, **event date/time**. **Optional:** venue, price, target platforms (default Instagram + X), brand-voice examples (pasted text or links).

**Output:** a promo kit object with four asset sections (social, poster, landing, email), each independently editable and each carrying its own status.

---

## 9. Assumptions

- The host system provides title, description, image, category/tags, and event date/time per event for v0; other fields (venue, price) may be added later.
- The host provides storage (per D1); review, feedback and approval come from the efimera ticket user, relayed through promo-tor (D5).
- Publishing (posting, emailing) and promotion monitoring are handled by promo-tor (D5) and/or third-party providers, not promo-kit.
- Event volume is low enough that per-request LLM/image cost is negligible.

---

## 10. Resolved questions

1. **Category/tags and date fields** — yes, included as v0 inputs (see §8, FR-1). Improves targeting, landing SEO, and cadence copy.
2. **Social platforms** — Instagram and X for v0 (see FR-2).
3. **LLM provider** — Anthropic (see NFR-3).
4. **Brand voice** — no existing brand-post corpus assumed; the user supplies example posts as pasted text or as links the service fetches (see FR-8).
5. **Poster** — no existing brand template; promo-kit ships a set of built-in, user-configurable templates (see FR-3).

---

## 11. Success metrics

- Reduction in staff time per event to produce marketing assets (target: hours → < 15 minutes of review).
- Share of events that actually get promoted across all channels (expected to rise as effort drops).
- Proportion of generated assets published with only minor edits (proxy for output quality/voice fit).
- Downstream: repeat-attendance and occupancy trends once promotion is consistent (tracked by the host, not promo-kit).

---

## 12. Evaluation

Quality is assessed in three layers. Layer 1 gates every commit; Layer 2 gates prompt/model changes; Layer 3 is the production ground truth the system is tuned toward.

### Golden set

A fixed set of ~15–20 representative event inputs — covering short and long titles/descriptions, missing optional fields, unusual characters, and edge cases — is maintained in the repo and run through the full pipeline by Layers 1 and 2. To keep outputs comparable across runs, the LLM is pinned to a fixed model and low/fixed temperature so eval results are reproducible (per the determinism principle).

### Layer 1 — Deterministic contract evals (CI, every commit)

Objective, code-checkable assertions over the golden set. No human or model judgment.

- **EV-1 — Structured output.** Every asset returns well-formed, individually addressable fields. *(FR-6)*
- **EV-2 — Social sizing.** Each social variant respects the target platform's caption length and hashtag limits: Instagram ≤ 2,200 chars and ≤ 30 hashtags; X ≤ 280 chars total (hashtags/links included). *(FR-2)*
- **EV-3 — Landing structured data.** The landing page emits valid schema.org `Event` JSON-LD with required properties present (`name`, `startDate`, `location`), validated against the schema / Google Rich Results requirements. *(FR-4)*
- **EV-4 — Email contract.** Email carries a subject, valid HTML body, and an unsubscribe placeholder. *(FR-5, NFR-7)*
- **EV-5 — Poster render.** The poster renders at the template's declared dimensions (v0 default 1080 × 1350 px), is non-empty, and text does not clip or overflow its bounds. No two events in the golden set render the same hero. *(FR-3, FR-3a)*
- **EV-6 — Input validation.** Malformed or incomplete requests return a structured error, never a 500. *(FR-10)*
- **EV-7 — Partial results.** With one generator forced to fail, the others still return and the failed asset reports an error status. *(FR-9)*
- **EV-8 — Fact grounding.** Structured input facts (date/time, price, venue, names) appear verbatim in the output, and no factual values are invented. This is the primary trust check for a small brand. *(D2)*

### Layer 2 — Quality evals (rubric-based, on prompt/model change)

Subjective quality scored by a rubric-based LLM-as-judge over the golden set, periodically calibrated with human spot-checks. Judge scores must not regress before a prompt or model change ships.

- **EV-9 — Brand-voice fit.** Output is scored against the supplied example posts / brand-voice profile. *(FR-8)*
- **EV-10 — Copy quality.** Clarity, presence of a call-to-action, absence of generic filler, correct register per platform.
- **EV-11 — Regeneration steering.** After applying a steering hint (e.g. "more playful"), the regenerated variant demonstrably moves in the requested direction. *(FR-7)*

### Layer 3 — Production metrics (ground truth, host-instrumented)

Offline evals predict quality; production confirms it. These require the host to report usage back or expose it via promo-kit's own telemetry.

- **EV-12 — Minor-edit publish rate.** Share of generated assets published with only minor edits — the single best proxy for real output quality. Requires the host to report edit distance between draft and published version. *(ties to §11)*
- **EV-13 — Regeneration rate.** How often staff regenerate an asset before accepting it; a high rate signals poor first-pass quality. *(FR-7)*
- **EV-14 — Cost and latency.** Per-asset latency, token usage, and cost tracked on every request. *(NFR-2, NFR-4, NFR-5)*
