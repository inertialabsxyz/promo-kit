# Feature Schedule — promo-kit

Self-contained phased prompts for **feature work** on the shipped service — additions that are not
in the production checklist and not part of the original six delivery phases. Each phase file is a
complete brief handed directly to a Claude Code agent; **agents never read each other's prompts**.

Single source of truth — phase files reference these by section and never restate them:

- `docs/promo-kit-requirements.md` — FR-N / NFR-N / EV-N / §N
- `docs/promo-kit-architecture.md` — §N

**This is additive work on a working service.** All delivery, production, and devtool phases are
merged and both gates are green. Every phase below must leave them green — there is no "broken
until integration" window.

**Gate baselines move as phases land — always re-read them here, never from a phase file.** If the
table below disagrees with what you measure on `main`, trust your measurement and flag the drift.

| State | `make check` | `make test-eval` |
|---|---|---|
| Before Run 1 | 389 passed | 186 passed, 1 skipped |
| **Before Run 2 (current `main`)** | **414 passed** | **187 passed, 1 skipped** |

The one persistent skip is the optional landing-polish path in `tests/eval/test_ev3_landing.py`:
`tests/eval/cassettes/landing/` is empty and recording it is deferred to a human pass. It stays a
skip.

---

## Sequencing Overview

```
Run 1 (single agent, shipped):   Phase 1 — Procedural poster artwork
Run 2 (single agent):            Phase 1 — Reader-visible landing facts
```

Each run is one phase, one agent, one branch. Nothing runs in parallel within a run, and the runs
are independent of each other: Run 1 touched only the poster generator and its template, Run 2
touches only the landing generator. Run 2 does not depend on Run 1 — it depends on whatever is on
`main`.

---

## Phase summary

| Run | File | Owns (writes) | Covers | Depends on | Parallel? |
|-----|------|---------------|--------|------------|-----------|
| 1 (shipped) | `phase-1-poster-artwork.md` | `generators/artwork.py` (**new**), `generators/poster.py`, `templates/poster/default.html`, `tests/unit/test_artwork.py` (**new**), `tests/eval/test_ev5_poster.py`, the FR-3 artwork subsection in `docs/promo-kit-requirements.md` | FR-3 (poster), FR-9 (fail-soft), EV-5, EV-8, §12 (determinism) | `main` at the time | no |
| 2 | `phase-1-landing-facts.md` | `generators/landing.py`, `tests/unit/test_landing.py`, `tests/eval/test_ev3_landing.py`, `tests/eval/test_ev8_grounding.py`, the FR-4 body-copy subsection in `docs/promo-kit-requirements.md` | FR-4 (landing), EV-1, EV-3, EV-8/D2, §12 (determinism) | current `main` | no |

---

## Why these features exist

### Run 1 — Procedural poster artwork *(shipped)*

FR-3 assumes the host supplies `event.imageUrl`. When it doesn't — or the URL is policy-rejected,
or the image is slow to load — `templates/poster/default.html` falls back to a **single fixed CSS
gradient**, identical for every event. Nothing derives colour, pattern, or composition from the
event's own details.

The evidence that this matters is in the golden set: **17 of 18 golden events carry no `imageUrl`**,
and the one that does (`jazz-night-full`, `https://example.org/img/jazz-night.jpg`) does not
resolve. So EV-5 today renders the same bare gradient eighteen times, and a host that doesn't supply
artwork gets visually identical posters for every event it promotes.

Phase 1 replaces that gradient with artwork **generated from the event itself** — a seeded palette
plus an SVG pattern derived from a stable hash of the title and category.

**Why procedural rather than an image model.** The Anthropic API has no text-to-image capability, so
real generative imagery would mean a second provider, an API key, per-poster cost, multi-second
latency inside the render budget, and non-reproducible output that breaks Layer 1 eval determinism.
Procedural artwork gets the visual result while keeping §12's determinism principle, FR-9's
fail-soft contract, and the offline test mandate intact — no new dependency, no network call, no
cost.

**A secondary gap this closes.** FR-3 and the template's own header comment both promise that
per-template styling "is exposed as CSS variables" so templates are themeable. No code path
overrides those variables today — the palette work makes that promise real.

### Run 2 — Reader-visible landing facts

The landing generator builds its JSON-LD and its body copy from the same `EventIn`, and only one of
them carries the facts. `build_event_jsonld` emits `startDate`, `location` and `offers.price`;
`build_body_html` takes just `(title, description)` and emits an `<h1>` and a paragraph. So a search
crawler is told when the event is, where, and how much — and the human reading the page is not.

The golden set shows the scale: **15 of 18 events supply at least one of `eventDate` / `venue` /
`price`** (15 dates, 13 venues, 13 prices), and today not one of those values reaches the body. This
is not a copywriting problem — the facts are already validated on `EventIn`, so surfacing them
invents nothing (D2) and needs no LLM.

The same phase fixes the meta description, which is assembled as `"{title} — {Category} event on
{date}."` and never reads `event.description`. That snippet is the one line competing for a click in
a search result, and it currently spends its opening words repeating the `<title>` tag and the rest
on a template. Leading with the event's own hook costs nothing and is what the field is for.

**Why this asset is worth the phase at all.** promo-kit stores nothing (D1), so landing output is
not a page the service serves — it is fragments the host pastes into its own event page: meta tags
into `<head>`, JSON-LD into a `<script type="application/ld+json">`, `bodyHtml` into the description
slot. The JSON-LD is the asset's real payload, since a small venue will not hand-author schema.org
markup. `bodyHtml` is currently the weakest of the four fields precisely because it is a passthrough
of a description the host already has; this phase is what makes it carry something the host did not
already send.

**Explicitly deferred: a call-to-action.** `EventIn` has no `ticketUrl`, so a "book now" link is an
FR-1 input-schema change against a frozen module, not an FR-4 body-copy change. It is a candidate
for a later run, not part of this one.

---

## Conventions shared by every phase

- **Quality gate:** `make check` (lint + type-check + test) must pass before **every** commit — no
  exceptions (`.claude/rules/testing.md`, `.claude/rules/commits.md`).
- **Pre-PR gate:** `make test-eval` (Layer 1 evals over the golden set) must pass before opening a
  PR for any change to a prompt, generator, response schema, or provider adapter. Every phase here
  qualifies — they all change a generator.
- **Both gates are already green on `main`.** You are adding to a working service: if a gate goes
  red, you broke it. Never commit past a red gate, and never adjust a test to match new behaviour
  without confirming the behaviour is what the phase asked for.
- **Commits:** `type(scope): description`, imperative, ≤ 72 chars, one logical change each.
  Scopes: `schemas`, `config`, `auth`, `api`, `orchestrator`, `providers`, `social`, `email`,
  `landing`, `poster`, `evals`, `tests`, `docs`, `repo`, `ci`.
- **Branch naming:** `feat/<short-name>` — no phase-number prefix; each run has one phase.
- **Review gate:** before opening a PR, spawn a review agent per `.claude/rules/review-gate.md`,
  pointing it at the requirement sections that run covers (Run 1: FR-3, EV-5. Run 2: FR-4, EV-3,
  EV-8).
- **PRs:** draft, targeting `main`, plus the agent run report comment
  (`.claude/rules/pull-requests.md`).
- **Frozen** (no feature phase edits these): `schemas.py`, `config.py`, `brandvoice.py`, `app.py`,
  `browser.py`, `generators/base.py`, `tests/eval/golden/events.json`. A phase that believes it must
  change one of these must **stop and flag it**.
- **Test mandate:** every feature commit ships a test; every bug fix ships a regression test that
  would have caught it.
- **Offline tests, always.** Neither the poster generator nor the landing base path uses an LLM, so
  neither has cassettes to replay — but the rest of the eval suite does. `PROMOKIT_RECORD=1` must
  never appear in these phases: none of them touches a prompt, and none may invalidate a cassette or
  move a Layer 2 baseline.
- **Invariants that hold in every phase:** fail-soft (a failing generator yields `status:"error"`
  for that asset only, FR-9); determinism (§12 — same input, same output); no invented facts
  (EV-8/D2); provider keys server-side only, never in a response or a log (NFR-6).
- **Out-of-scope guardrails:** nobody adds an image model, a stock-photo API, an object store, a job
  queue, or persistence. If a phase seems to need one, stop and flag it.

## How to dispatch

### Run 1 — `phase-1-poster-artwork.md` *(shipped)*

1. Run the phase on `feat/poster-artwork`.
2. Review the rendered PNGs by hand — a green EV-5 proves the posters are the right size and
   mutually distinct, not that they look good. This is a visual feature; look at the output.
3. Spawn the review agent, open the draft PR, post the agent run report.

### Run 2 — `phase-1-landing-facts.md`

1. Run the phase on `feat/landing-facts`.
2. Read the rendered landing output by hand — a green EV-3 proves the venue string is present, not
   that the page reads well. Check the snippet reads like a sentence someone would click, and that
   an event supplying only a date still reads naturally.
3. Spawn the review agent, open the draft PR, post the agent run report.
