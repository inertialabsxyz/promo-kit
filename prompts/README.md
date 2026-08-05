# Project Schedule — promo-kit

Self-contained phased prompts implementing the promo-kit spec. Each phase file is a complete
brief handed directly to a Claude Code agent; **agents never read each other's prompts**. The
single source of truth is the spec — phase files reference it by section and never restate its
formulas:

- `docs/promo-kit-requirements.md` — FR-N / NFR-N / EV-N / §N
- `docs/promo-kit-architecture.md` — §N (components, API, generation detail)

> These prompts live in a **separate private repo** (inertialabsxyz org) and are git-ignored by
> the promo-kit repo. They are working artifacts, not part of the shipped codebase.

---

## Sequencing Overview

```
Step 1 (single agent):        Phase 1 — Foundation & frozen contracts
                                          │
        ┌──────────────┬──────────────────┼──────────────┬──────────────┐
Step 2  │              │                  │              │              │
(parallel):  Phase 2a — Social   Phase 2b — Email   Phase 2c — Landing   Phase 2d — Poster
        └──────────────┴──────────────────┼──────────────┴──────────────┘
                                     merge all four
                                          │
Step 3 (single agent):        Phase 3 — Integration, evals, docs
```

**Dispatch rules:**
1. Run Phase 1; review; **merge to main** before anything else.
2. Launch Phases 2a–2d concurrently on separate branches — they touch disjoint files. Merge all
   four to main before Step 3.
3. Run Phase 3 last. Its verification *is* the spec's definition of done.

Do not start Step 2 until Phase 1 is merged. Do not start Phase 3 until all four generators are
merged.

---

## Phase summary

| Phase | File | Owns (writes) | Depends on | Parallel? |
|-------|------|---------------|------------|-----------|
| 1 | `phase-1-foundation.md` | `schemas.py`, `config.py`, `auth.py`, `app.py`, `orchestrator.py`, `providers/` (Anthropic + cassette + stub), `generators/base.py` + registry, `brandvoice.py`, generator **stubs**, golden set, cassette machinery, EV-6/EV-7 evals | nothing (first phase) | no |
| 2a | `phase-2a-social.md` | `generators/social.py`, `tests/unit/test_social.py`, `tests/integration/test_social_api.py`, `tests/eval/test_ev2_social.py` | Phase 1 | **yes** (with 2b/2c/2d) |
| 2b | `phase-2b-email.md` | `generators/email.py`, `templates/email/`, `tests/unit/test_email.py`, `tests/eval/test_ev4_email.py` | Phase 1 | **yes** |
| 2c | `phase-2c-landing.md` | `generators/landing.py`, `tests/unit/test_landing.py`, `tests/eval/test_ev3_landing.py` | Phase 1 | **yes** |
| 2d | `phase-2d-poster.md` | `generators/poster.py`, `templates/poster/`, `tests/integration/test_poster.py`, `tests/eval/test_ev5_poster.py` | Phase 1 | **yes** |
| 3 | `phase-3-integration.md` | `tests/eval/test_ev1_structure.py`, `tests/eval/test_ev8_grounding.py`, `tests/integration/test_promokit_e2e.py`, `README.md` | Phases 2a–2d | no |

---

## How §13's six phases map to these six files

The spec's `architecture.md §13` lists: Skeleton, Social, Email, Landing, Poster, Regenerate.
This schedule preserves all six units of work but re-groups them for maximum parallelism:

- **Skeleton → Phase 1.** Plus the frozen contracts, stubs, and golden set.
- **Social / Email / Landing / Poster → Phases 2a–2d,** run in parallel because each owns a
  disjoint `generators/*.py` file and depends only on Phase 1's frozen contracts — never on
  another generator's runtime behaviour.
- **Regenerate → folded into Phase 1.** §13 notes it "can land alongside Social." The regenerate
  endpoint dispatches generically through the frozen generator registry, and the generator
  interface accepts the optional steering `hint` from the start — so `POST /promokit/regenerate`
  works for each asset the moment that asset's Phase 2 generator merges, with no separate phase.
  Phase 3 validates it end-to-end against every real generator.

---

## Conventions shared by every phase

- **Quality gate:** `make check` (lint + type-check + test) must pass before **every** commit —
  no exceptions (`.claude/rules/testing.md`, `.claude/rules/commits.md`).
- **Pre-PR gate:** `make test-eval` (Layer 1 evals over the golden set) must pass before opening
  a PR for any change to a prompt, generator, response schema, or provider adapter.
- **Commits:** `type(scope): description`, imperative, ≤ 72 chars, one logical change each.
  Scopes: `schemas`, `config`, `auth`, `api`, `orchestrator`, `providers`, `social`, `email`,
  `landing`, `poster`, `prompts`, `evals`, `tests`, `docs`.
- **Branch naming:** `feat/phase-<id>-<short-name>`.
- **Frozen after Phase 1** (no later phase edits these): `schemas.py`, `config.py`,
  `providers/`, `generators/base.py` + the registry, `brandvoice.py`, and the golden-set
  fixture. A parallel phase that thinks it needs to change one of these must stop and flag it —
  editing a frozen contract on a parallel branch is the #1 merge conflict.
- **Test mandate:** every feature commit ships a test; every bug fix ships a regression test.
- **Offline LLM in tests = cassettes.** Content-bearing generator/eval tests replay real responses
  recorded once under `tests/eval/cassettes/<asset>/` (record with `PROMOKIT_RECORD=1`; CI only
  replays — never live). A missing cassette is a hard error signalling prompt drift, not a fallback.
  The tiny `StubLLMProvider` is used only where LLM content is irrelevant (fail-soft / EV-7). Each
  generator owns its own cassette subdir; no phase edits another's.
- **Fail-soft & determinism invariants hold in every phase:** a failing generator yields
  `status:"error"` for that asset only; the LLM is pinned to a fixed model + low/fixed
  temperature; no input facts are invented.
- **Provider keys are server-side only** — never echoed in responses or logs.

## How to dispatch

1. Run Phase 1; review; merge to main.
2. Launch Phases 2a, 2b, 2c, 2d concurrently (separate branches, disjoint files); merge all four.
3. Run Phase 3; the repo is then submission-ready — `make check` **and** `make test-eval` green.
