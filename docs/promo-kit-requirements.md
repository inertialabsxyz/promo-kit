# Promo Kit — Requirements

**Project:** promo-kit
**Version:** 0.1 (draft)
**Date:** 2026-07-10
**Owner:** Andy (Forward Deployed Engineer)

---

## 1. Background

A small culture centre has its own custom online ticket system (Node/JS). The staff do not have much time or labour. The real bottleneck is PR, marketing and sales, not the ticket system. At this time, staff make the social posts, a poster, a web page and an email manually for each event. They start again from zero for each event.

**promo-kit** is a standalone service. It receives the basic details of an event and returns a bundle of editable marketing assets ("a promo kit"). It runs independently of the ticket system. A host uses it through an HTTP API, so it operates as a plugin. It is not coupled to the database or the internal code of the host system.

In the agreed deployment, the ticket system (**efimera ticket**) does not call promo-kit directly. It asks the separate **promo-tor** service to promote an event. promo-tor is the host that calls promo-kit (see D5). In this document, "the host" is the system that calls the API. In that deployment, the host is promo-tor.

---

## 2. Goals

- Decrease the time that staff use to make the marketing assets for each event, from hours to minutes.
- Generate consistent marketing assets that agree with the brand, automatically, from minimal input.
- Keep the service decoupled and reusable. It is a plugin that any host can call.
- Keep a human in the loop. Each generated item is a **draft**. A human reviews, edits and approves it before it is published.

### Non-goals (v1)

- promo-kit is not a platform that publishes. It generates assets. It does not post to social networks, and it does not send emails. The separate **promo-tor** service publishes (see D5).
- It is not an email service provider. It does not deliver email, it is not responsible for deliverability, and it does not process unsubscribe requests.
- It is not a CRM or a segmentation engine.
- It is not responsible for the acquisition of a cold audience (press, partnerships). Humans continue to do that work.

---

## 3. Scope

### In scope (v1)

- An HTTP API. It accepts event details (title, description, image, and optional fields) and returns a promo kit.
- Four asset types in each kit: **social copy** (multi-variant), **poster image**, **SEO landing-page content**, **email draft**.
- Regeneration of one asset, with an optional steering hint.
- Editable output. Each asset is a discrete, structured field. The host can render each field in an editable form.

### Out of scope (v1)

- Persistent storage of promo kits in the service (see Decision D1: the host owns storage).
- Direct posts, sends or publication. promo-tor does these tasks (see D5).
- Analytics, and the measurement of conversions.
- Account management for multiple tenants, and billing.

---

## 4. Key decisions

**D1 — Stateless service; host owns storage and edits.**
promo-kit generates a promo kit and returns it as JSON. The host stores the draft, keeps the edits and controls publication. In the agreed deployment, that host is promo-tor. The efimera ticket user gives the review and the approval (D5). Rationale: this design is the simplest and the most similar to a plugin. The service has no database, and the edit state stays with the event. *(Alternative: a stateful variant that keeps kits and has GET/PATCH/regenerate endpoints. This alternative is deferred. We will not do it unless a host without its own storage needs it.)*

**D2 — Draft-and-approve, always.** No asset is published automatically. This protects the brand voice and the factual accuracy (dates, prices, names) of a small brand.

**D3 — Brand voice via few-shot prompting, not fine-tuning.** A small number of the best past posts of the centre go into the prompt. The cost is almost zero, and it is easy to adjust.

**D4 — Python stack; posters via headless-browser CSS templates.** The service is in **Python** because the other projects of the team use Python. promo-kit is decoupled from the Node/JS host (D1, NFR-1). Thus the team can select any language for the service. Posters (FR-3) are written as **HTML+CSS templates**. A **headless browser (Playwright for Python)** rasterises them.

This approach gives full modern CSS layout. It also controls text wrap and overflow for event copy of variable length, with no additional work. CSS variables (colours, fonts, logo) set the theme. *(Alternative that we examined: Node + Satori. It renders with no browser and no Chromium, in about 100ms. We rejected it because we want to keep a single Python stack. The cost is that the container must include Chromium, and each render takes about 1–2s. This cost is acceptable at the event volume of the centre.)*

**D5 — Publishing lives in a separate service, promo-tor; promo-kit stays a pure generator.** Automated, scheduled publication of approved assets is the task of **promo-tor** ([`inertialabsxyz/promo-tor`](https://github.com/inertialabsxyz/promo-tor)). The targets are social channels, an email provider and a hosted landing page. The promo-tor repository is private. Its requirements are agreed, but it is not built yet. promo-tor is a separate stateful service. It calls promo-kit through this HTTP API, the same as any other host.

promo-tor owns storage, approvals, schedules, channel credentials and publication. Each approval is bound to a hash of the exact content that was approved. D1 (stateless) and D2 (draft-and-approve) of promo-kit do not change. promo-tor only automates the execution of an approval. It never grants an approval, and it publishes only content that a human approved.

Rationale: publication needs a database, a scheduler, retries, idempotency and OAuth credentials. None of these items belong in a stateless generator that evals control. *(Alternative that we examined: a publication module in promo-kit. We rejected it because it breaks D1. It also couples the release cycle of promo-kit to publication concerns.)*

The agreed flow, from start to end:

1. **efimera ticket** asks promo-tor to promote one of its events.
2. **promo-tor** records the event and sends it to promo-kit (`POST /promokit`). promo-kit then generates the promotional assets. In this deployment, promo-tor is the only caller of promo-kit. efimera ticket never calls promo-kit directly.
3. promo-tor gets feedback on the drafts from the efimera ticket user. If the user approves, promo-tor posts the content to the accounts that are linked to the user or organisation.
4. promo-tor monitors deadlines and other indicators. It decides if an action is necessary to improve the promotion. Before it does an action, it always asks the efimera ticket user for approval.

Step 4 increases the remit of promo-tor. Before, promo-tor only did a schedule. Now it also proposes actions. But step 4 does not increase its authority. A proposed action is a draft, the same as all other drafts, and D2 applies to it without change. promo-tor monitors and publishes, and both tasks are stateful and stay fully in promo-tor. The only part of promo-kit is to generate or regenerate assets (FR-7) if promo-tor asks.

---

## 5. Functional requirements

**FR-1 — Generate a promo kit.** If the request contains a minimum of a title and a description, the service returns a promo kit with all four asset types. The image and the other fields are optional.

**FR-2 — Social copy.** Produce multiple variants for each event: announcement, mid-cycle and last-call. Size and format each variant correctly for its target platform. The target platforms for v0 are **Instagram** and **X**. Each platform has hard limits, and EV-2 enforces them:

- **Instagram**: the caption is ≤ 2,200 characters, and it has ≤ 30 hashtags.
- **X**: the total is ≤ 280 characters. Hashtags and links count in this total. v0 targets the free-tier limit of 280. Premium long posts are out of scope.

**FR-3 — Poster image.** Produce a poster. Fill a template with the event details and the event image, and render it to an image file or URL. The centre has no brand template. Thus promo-kit ships a **set of built-in poster templates**. The user can select and configure these templates (colours, fonts, logo). promo-kit does not try to match a design that already exists.

Templates are written as **HTML+CSS**. A **headless browser (Playwright for Python)** renders them to an image. Each template makes its styles available as CSS variables (see D4).

The v0 default template renders at **1080 × 1350 px (4:5 portrait)**. This ratio is the tallest in-feed ratio of Instagram, so the poster is also a native social image. Other sizes (1080×1920 Stories, 1080×1080 square) will be supported later through `templateId`. They are out of scope for v0.

**FR-3a — Generated hero artwork.** A host-supplied image is optional. The poster must not use one identical hero for every event that it promotes. If no usable image is available, the hero is **artwork generated from the event itself**. The poster palette (the CSS variables of the template) is derived together with the artwork. No usable image is available in these cases:

- The host did not supply an image.
- The address policy refused the URL.
- The image did not load within the bounded wait.

The artwork is **deterministic**. The same event gives byte-identical artwork in all processes. Sometimes you edit a field that the artwork does not derive from. If you then render again, the artwork does not change (§12).

The service makes the artwork **offline**. It uses no image model, no stock-photo API and no network call. The artwork derives only from the details of the event. It invents nothing, and it contains no event text (D2).

If a host-supplied image loads, the service always uses it. The artwork is the layer below the image. It does not replace the image. *(EV-5 also asserts that no two events in the golden set render the same hero.)*

**FR-4 — SEO landing page.** Produce content for the landing page:

- Meta title.
- Meta description.
- Body copy.
- schema.org `Event` structured data (JSON-LD).

The structured data makes the event eligible for pickup by search engines and aggregators.

**FR-5 — Email draft.** Produce a subject line and an HTML body that are suitable for an announcement email.

**FR-6 — Editable output.** The service returns each asset as structured data, and the host can address each asset individually. Thus the host can show editable fields, not one opaque blob.

**FR-7 — Regenerate a single asset.** The host can request the regeneration of one asset (for example, only the social copy). The request can include an optional free-text steering hint. The service does not build the other assets again.

**FR-8 — Brand voice input.** The service accepts an optional brand-voice profile to steer the tone. The host can supply the profile in two forms:

- **Pasted example posts**.
- **Links**. The service fetches each link and extracts the text.

Pasted text is the reliable base path. Link fetch is an opt-in convenience. If a URL is unreachable, link fetch degrades gracefully (see FR-9).

**FR-9 — Graceful partial results.** If one asset generator fails, the other generators still return their assets. The failed asset reports an error status. The whole request does not fail.

**FR-10 — Input validation.** If a request does not have the required fields, reject it. Return a clear, structured error.

---

## 6. Non-functional requirements

**NFR-1 — Decoupled/plugin.** promo-kit has no dependency on the database or the code of the host. The only interface is the documented HTTP API.

**NFR-2 — Asynchronous-friendly.** Generation can take several seconds (LLM + image). The API must not block the request path of the host. Async generation, per-asset timeouts, or both, give this support. (Refer to the architecture document for the sync option and the job-based option.)

**NFR-3 — Configurable.** The LLM provider and model, the prompt templates, the poster template and the platform list are configuration. They are not hard-coded. The default provider for v0 is **Anthropic**. The default platform list is Instagram and X.

**NFR-4 — Observability.** Structured logs and basic metrics:

- Requests.
- Latency for each asset.
- Failure rates.
- Token usage and cost.

**NFR-5 — Cost-aware.** Track LLM token usage. At the event volume of the centre, we expect the costs to be small. But the costs must be visible.

**NFR-6 — Security.**

- API access is authenticated (API key or token).
- Responses that the client can see contain no secrets.
- Only the server keeps the provider keys.

**NFR-7 — Compliance-ready.** The output supports downstream consent and unsubscribe functions. For example, the email body has space for an unsubscribe placeholder. The service itself sends nothing.

**NFR-8 — Portability.** promo-kit runs as a small containerised **Python** service (see D4). You can deploy it independently of the host. The container includes the Playwright Chromium runtime that renders the posters.

---

## 7. User stories

- *As centre staff,* if I create an event with a title, description and image, I want a full set of draft marketing assets automatically. Then I do not make them by hand.
- *As centre staff,* I want to edit each generated asset before it is published, so that the final words are mine.
- *As centre staff,* if I do not like the social copy, I want to regenerate only that asset with a hint (for example, "more playful"). I do not want to do all the assets again.
- *As the host system,* I want to call one API and store the result myself, so that promo-kit stays a stateless plugin that I control.
- *As the centre,* I want the assets to agree with our voice, so that automation does not make us sound generic.

---

## 8. Inputs and outputs (summary)

**Inputs (v0):** title, description, image, **category/tags**, **event date/time**. **Optional:** venue, price, target platforms (default Instagram + X), brand-voice examples (pasted text or links).

**Output:** a promo kit object with four asset sections (social, poster, landing, email). Each section is independently editable, and each section has its own status.

---

## 9. Assumptions

- For v0, the host system supplies the title, description, image, category/tags and event date/time for each event. We can add other fields (venue, price) later.
- The host supplies storage (see D1). The efimera ticket user gives the review, the feedback and the approval, and promo-tor relays them (D5).
- promo-tor (D5), third-party providers, or both, publish (post, send emails) and monitor the promotion. promo-kit does not do these tasks.
- The event volume is low. Thus the LLM and image cost for each request is negligible.

---

## 10. Resolved questions

1. **Category/tags and date fields** — yes, they are v0 inputs (see §8, FR-1). They improve the audience target, the landing SEO and the cadence copy.
2. **Social platforms** — Instagram and X for v0 (see FR-2).
3. **LLM provider** — Anthropic (see NFR-3).
4. **Brand voice** — we do not assume that a corpus of brand posts exists. The user supplies example posts as pasted text, or as links that the service fetches (see FR-8).
5. **Poster** — no brand template exists. promo-kit ships a set of built-in templates that the user can configure (see FR-3).

---

## 11. Success metrics

- The decrease in the staff time that is necessary to make the marketing assets for each event. The target is from hours to < 15 minutes of review.
- The share of events that get promotion on all channels. We expect this share to increase as the effort decreases.
- The proportion of generated assets that are published with only minor edits. This proportion is a proxy for output quality and voice fit.
- Downstream: trends in repeat attendance and occupancy after the promotion becomes consistent. The host tracks these trends, not promo-kit.

---

## 12. Evaluation

The quality assessment has three layers. Layer 1 is the gate for each commit. Layer 2 is the gate for prompt changes and model changes. Layer 3 is the production ground truth, and the system is tuned toward it.

### Golden set

The repo contains and maintains a fixed set of about 15–20 representative event inputs. The set covers:

- Short and long titles and descriptions.
- Optional fields that are absent.
- Unusual characters.
- Edge cases.

Layers 1 and 2 run this set through the full pipeline. The LLM is pinned to a fixed model and a low, fixed temperature. This makes the eval results reproducible and comparable across runs. This agrees with the determinism principle.

### Layer 1 — Deterministic contract evals (CI, every commit)

Objective assertions over the golden set that code can check. There is no human judgment and no model judgment.

- **EV-1 — Structured output.** Each asset returns well-formed fields that are individually addressable. *(FR-6)*
- **EV-2 — Social sizing.** Each social variant respects the caption length limit and the hashtag limit of its target platform. Instagram: ≤ 2,200 chars and ≤ 30 hashtags. X: ≤ 280 chars total, hashtags and links included. *(FR-2)*
- **EV-3 — Landing structured data.** The landing page emits valid schema.org `Event` JSON-LD. The required properties (`name`, `startDate`, `location`) are present. The eval validates the JSON-LD against the schema and the Google Rich Results requirements. *(FR-4)*
- **EV-4 — Email contract.** The email has a subject, a valid HTML body and an unsubscribe placeholder. *(FR-5, NFR-7)*
- **EV-5 — Poster render.** The poster renders at the declared dimensions of the template (v0 default 1080 × 1350 px). It is not empty. Text does not clip or overflow its bounds. No two events in the golden set render the same hero. *(FR-3, FR-3a)*
- **EV-6 — Input validation.** Malformed or incomplete requests return a structured error. They never return a 500. *(FR-10)*
- **EV-7 — Partial results.** If the eval forces one generator to fail, the other generators still return. The failed asset reports an error status. *(FR-9)*
- **EV-8 — Fact grounding.** Structured input facts (date/time, price, venue, names) appear verbatim in the output. The output invents no factual values. This eval is the primary trust check for a small brand. *(D2)*

### Layer 2 — Quality evals (rubric-based, on prompt/model change)

An LLM-as-judge uses a rubric to score subjective quality over the golden set. Human spot-checks calibrate the judge periodically. Before a prompt change or a model change ships, the judge scores must not regress.

- **EV-9 — Brand-voice fit.** The judge scores the output against the supplied example posts or the brand-voice profile. *(FR-8)*
- **EV-10 — Copy quality.** The judge scores clarity, the presence of a call-to-action, the absence of generic filler, and the correct register for each platform.
- **EV-11 — Regeneration steering.** After the service applies a steering hint (for example, "more playful"), the regenerated variant clearly moves in the requested direction. *(FR-7)*

### Layer 3 — Production metrics (ground truth, host-instrumented)

Offline evals predict quality. Production confirms it. For these metrics, the host must report usage back, or the usage must be available through the telemetry of promo-kit.

- **EV-12 — Minor-edit publish rate.** The share of generated assets that are published with only minor edits. This rate is the single best proxy for real output quality. The host must report the edit distance between the draft and the published version. *(ties to §11)*
- **EV-13 — Regeneration rate.** How frequently staff regenerate an asset before they accept it. A high rate is a sign of poor first-pass quality. *(FR-7)*
- **EV-14 — Cost and latency.** The service tracks the latency, token usage and cost of each asset on every request. *(NFR-2, NFR-4, NFR-5)*
