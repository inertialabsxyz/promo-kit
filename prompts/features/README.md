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
| **Before this run (current `main`)** | **389 passed** | **186 passed, 1 skipped** |

---

## Sequencing Overview

```
Step 1 (single agent):   Phase 1 — Procedural poster artwork
```

One phase, one agent, one branch. Nothing runs in parallel: the change is confined to the poster
generator and its template, and there is no second workstream to overlap with.

---

## Phase summary

| Phase | File | Owns (writes) | Covers | Depends on | Parallel? |
|-------|------|---------------|--------|------------|-----------|
| 1 | `phase-1-poster-artwork.md` | `generators/artwork.py` (**new**), `generators/poster.py`, `templates/poster/default.html`, `tests/unit/test_artwork.py` (**new**), `tests/eval/test_ev5_poster.py`, the FR-3 artwork subsection in `docs/promo-kit-requirements.md` | FR-3 (poster), FR-9 (fail-soft), EV-5, EV-8, §12 (determinism) | current `main` | no |

---

## Why this feature exists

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

---

## Conventions shared by every phase

- **Quality gate:** `make check` (lint + type-check + test) must pass before **every** commit — no
  exceptions (`.claude/rules/testing.md`, `.claude/rules/commits.md`).
- **Pre-PR gate:** `make test-eval` (Layer 1 evals over the golden set) must pass before opening a
  PR for any change to a prompt, generator, response schema, or provider adapter. Phase 1 qualifies
  — it changes a generator.
- **Both gates are already green on `main`.** You are adding to a working service: if a gate goes
  red, you broke it. Never commit past a red gate, and never adjust a test to match new behaviour
  without confirming the behaviour is what the phase asked for.
- **Commits:** `type(scope): description`, imperative, ≤ 72 chars, one logical change each.
  Scopes: `schemas`, `config`, `auth`, `api`, `orchestrator`, `providers`, `social`, `email`,
  `landing`, `poster`, `evals`, `tests`, `docs`, `repo`, `ci`.
- **Branch naming:** `feat/<short-name>` — no phase-number prefix; this run has one phase.
- **Review gate:** before opening a PR, spawn a review agent per `.claude/rules/review-gate.md`,
  pointing it at `docs/promo-kit-requirements.md` FR-3 and EV-5.
- **PRs:** draft, targeting `main`, plus the agent run report comment
  (`.claude/rules/pull-requests.md`).
- **Frozen** (no feature phase edits these): `schemas.py`, `config.py`, `brandvoice.py`, `app.py`,
  `browser.py`, `generators/base.py`, `tests/eval/golden/events.json`. A phase that believes it must
  change one of these must **stop and flag it**.
- **Test mandate:** every feature commit ships a test; every bug fix ships a regression test that
  would have caught it.
- **Offline tests, always.** The poster generator uses no LLM, so it has no cassettes — but the rest
  of the eval suite does. `PROMOKIT_RECORD=1` must never appear here: this phase touches no prompt
  and must invalidate no cassette.
- **Invariants that hold in every phase:** fail-soft (a failing generator yields `status:"error"`
  for that asset only, FR-9); determinism (§12 — same input, same output); no invented facts
  (EV-8/D2); provider keys server-side only, never in a response or a log (NFR-6).
- **Out-of-scope guardrails:** nobody adds an image model, a stock-photo API, an object store, a job
  queue, or persistence. If a phase seems to need one, stop and flag it.

## How to dispatch

1. Run Phase 1 on `feat/poster-artwork`.
2. Review the rendered PNGs by hand — a green EV-5 proves the posters are the right size and
   mutually distinct, not that they look good. This is a visual feature; look at the output.
3. Spawn the review agent, open the draft PR, post the agent run report.
