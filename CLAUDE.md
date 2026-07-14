# promo-kit

A standalone, **stateless** HTTP service that turns an event's basic details into a bundle of
editable marketing assets — a "promo kit". It runs independently of any host system and is
consumed over an HTTP API, so it behaves as a plugin: no coupling to the host's database or code.

Given an event (title, description, image, date, category, optional venue/price), it returns four
assets, each individually editable and each carrying its own status:

- **Social copy** — announce / mid-cycle / last-call variants per platform (Instagram, Facebook).
- **Poster image** — an HTML/CSS template rendered to PNG via a headless browser.
- **SEO landing content** — meta title/description, body copy, and schema.org `Event` JSON-LD.
- **Email draft** — subject + HTML body with an unsubscribe placeholder.

Everything generated is a **draft** for a human to review, edit, and approve. promo-kit publishes
nothing and stores nothing persistent — the host owns storage, edits, and publishing.

Full spec: `docs/promo-kit-requirements.md` · `docs/promo-kit-architecture.md`.

## Tech stack

- **Language:** Python.
- **API:** FastAPI on an ASGI server (uvicorn); Pydantic for validation and response schemas.
- **Orchestration:** `asyncio` — the four generators fan out concurrently, each with its own
  timeout, so one failing asset never sinks the request (fail-soft partial results).
- **LLM:** Anthropic (default), behind a swappable provider adapter; brand voice via few-shot.
- **Poster rendering:** HTML/CSS templates → PNG via Playwright (Chromium); theming via CSS variables.
- **Packaging:** Docker (bundles the Playwright Chromium runtime).

## Design principles

- **Decoupled / plugin** — interaction is solely via the documented HTTP API (NFR-1).
- **Draft-and-approve, always** — no asset is auto-published (D2).
- **Fail-soft** — a failing generator returns `status:"error"` for that asset only (FR-9).
- **Deterministic where it counts** — the LLM is pinned to a fixed model + low/fixed temperature
  so evals are reproducible and input facts are never invented (D2, §12).
- **Configurable** — provider/model, prompts, poster template, and platform list are config, not code.
- **LLM is content, not control** — routing, validation, and state stay in deterministic code.

## Endpoints

- `POST /promokit` — event in, full promo kit out (always `200`; per-asset errors inline).
- `POST /promokit/regenerate` — re-roll a single asset with an optional steering hint.

## Working conventions

The `.claude/rules/` directory holds the enforceable rules — read them before working:

- **`.claude/rules/testing.md`** — the quality gate, test mandate, and the Layer 1 evals.
- **`.claude/rules/commits.md`** — commit format and scopes; auto-commit each logical change.
- **`.claude/rules/review-gate.md`** — spawn a review agent before every PR (hard gate).
- **`.claude/rules/pull-requests.md`** — draft PRs to `main` + the agent run report comment.

### Phased / parallel builds

When a build is large enough to split across multiple agents and decomposes into modules with
disjoint file ownership (e.g. the delivery phases in `docs/promo-kit-architecture.md` §13),
decompose the spec into a `prompts/` folder of self-contained phased briefs rather than one
monolithic prompt. Two checked-in templates drive this:

- **`.claude/templates/agent-coordination.md`** — the **methodology**: read it first. Derives the
  module/file-ownership map, the dependency graph → phase assignment, parallel-vs-sequential rules,
  the Phase 1 foundation/frozen-contracts/stubs pattern, and the final integration phase. Output is
  one file per phase plus a `prompts/README.md` schedule.
- **`.claude/templates/agent-prompts.md`** — the **scaffold**: the shape of one filled-in prompt set
  (sequencing diagram + per-phase Branch / Context / Task / Do Not Touch / Verification).

Invariants: one source of truth (phase files reference the spec by section, never restate it);
self-contained prompts (no agent reads another's); disjoint ownership enforced by "Do Not Touch";
stubs first (Phase 1 stubs later modules); freeze shared contracts (types, schema, config) in
Phase 1; a consumer mocks a producer's stub, never implements it; concrete verification (commands +
expected output); sequential by default — parallelise only when independence is proven.

### Quality gate

`make check` (lint + type-check + test) **must pass before every commit** — no exceptions. If it
fails, diagnose and fix before continuing. `make test-eval` (Layer 1 deterministic evals over the
golden set) is the additional **pre-PR** gate for any change to a prompt, generator, response
schema, or provider adapter.

### Golden rules

- Every feature commit ships with a test; every bug fix ships with a regression test.
- Requirements are the source of truth — implement exactly what `docs/` specifies, no more.
- The base path must work without any optional step; enrichment (brand-voice links, LLM-polished
  landing copy) is opt-in and degrades gracefully.
- Validate untrusted input at the API boundary; trust internal types.
- Provider keys are server-side only — never echoed in responses or logs.
</content>
