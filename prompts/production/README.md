# Production Schedule — promo-kit

Self-contained phased prompts implementing `docs/production-checklist.md`. Each phase file is a
complete brief handed directly to a Claude Code agent; **agents never read each other's prompts**.

Single source of truth — phase files reference these by section and never restate them:

- `docs/production-checklist.md` — Critical path, Blockers 1–8, Sequencing, Out of scope
- `docs/promo-kit-requirements.md` — FR-N / NFR-N / EV-N / §N
- `docs/promo-kit-architecture.md` — §N

> These prompts live in a **separate private repo** (inertialabsxyz org) and are git-ignored by the
> promo-kit repo. They are working artifacts, not part of the shipped codebase.

**This is a hardening run, not a greenfield build.** The service already works: all six delivery
phases are merged and both gates are green. Every phase below must leave them green — there is no
"broken until integration" window.

**Gate baselines move as phases land — always re-read them here, never from a phase file.**

| State | `make check` | `make test-eval` |
|---|---|---|
| Before this run | 101 passed | 177 passed, 1 skipped |
| Phase 0 merged | 101 passed | 177 passed, 1 skipped |
| **Phase 1 merged (current `main`)** | **155 passed** | **186 passed, 1 skipped** |
| Phases 2a–2d merged (verified by trial merge) | 235 passed | 186 passed, 1 skipped |

Phase 1 raised the eval count from 177 to 186 by adding EV-6 assertions for the new input caps.
The verification blocks in `phase-1`, `phase-2a`, `phase-2b` and `phase-2c` still say 177; that
number was correct when written and is now stale. All three Step 2 agents flagged it independently
— treat this table as the source of truth.

---

## Sequencing Overview

```
Step 0 (single agent):    Phase 0 — Latency baseline   [needs a live provider key]
                                        │
Step 1 (single agent):    Phase 1 — Foundation: contracts, config, boundary, test-infra
                                        │
        ┌───────────────┬───────────────┼───────────────┬───────────────┐
Step 2  │               │               │               │               │
(parallel):   Phase 2a —      Phase 2b —      Phase 2c —      Phase 2d —
              Social          Poster          Observability   Deploy &
              concurrency     lifecycle       & retry         hardening
        └───────────────┴───────────────┼───────────────┴───────────────┘
                                   merge all four
                                        │
Step 3 (single agent):    Phase 3 — CI, end-to-end verification, docs
```

**Dispatch rules:**

1. Run Phase 0 first. It needs a live key and makes real (billed) provider calls. Its output —
   `docs/latency-baseline.md` — sets the timeout and retry numbers, **and applies them to
   `config.py`** (`asset_timeout_seconds` 20.0 → 45.0, `provider_max_retries` 1,
   `provider_timeout_seconds` 35.0), since the data showed the 20s budget failed every sampled live
   request. Phase 1 freezes the remaining settings around them. Review and merge.
2. Run Phase 1; review; **merge to main** before anything else. It freezes the shared contracts
   every Step 2 phase compiles against.
3. Launch Phases 2a–2d concurrently on separate branches — they touch disjoint files. Merge all
   four before Step 3.
4. Run Phase 3 last. Its verification *is* the checklist's definition of done.

Do not start Step 2 until Phase 1 is merged. Do not start Phase 3 until all four Step 2 phases are
merged.

---

## Phase summary

| Phase | File | Owns (writes) | Covers | Depends on | Parallel? |
|-------|------|---------------|--------|------------|-----------|
| 0 | `phase-0-latency-baseline.md` | `docs/latency-baseline.md`, **the three timeout/retry fields in `config.py`** + `tests/unit/test_config.py` | Critical path step 0 | nothing | no |
| 1 | `phase-1-foundation.md` | `config.py`, `schemas.py`, `brandvoice.py`, await-updates in `social.py`/`email.py`, `app.py` wiring, **stubs** `browser.py` · `observability.py` · `ratelimit.py`, `tests/conftest.py`, `tests/integration/test_social_api.py`, `tests/unit/test_schemas.py` · `test_brandvoice.py`, `tests/eval/test_ev6_validation.py` | Blocker 4, issues #5 + #6, the async half of Blocker 2 | Phase 0 | no |
| 2a | `phase-2a-social-concurrency.md` | `generators/social.py`, `tests/unit/test_social.py` | Blocker 2 (issue #4) | Phase 1 | **yes** |
| 2b | `phase-2b-poster-lifecycle.md` | `browser.py`, `generators/poster.py`, `tests/integration/test_poster.py`, `tests/eval/test_ev5_poster.py` | Blocker 3 | Phase 1 | **yes** |
| 2c | `phase-2c-observability.md` | `observability.py`, `orchestrator.py`, `providers/llm.py`, `tests/unit/test_providers.py`, `tests/unit/test_observability.py` | Blockers 5 + 6 | Phase 1 | **yes** |
| 2d | `phase-2d-deploy-hardening.md` | `Dockerfile`, `.dockerignore`, `Makefile`, `ratelimit.py`, `docs/deployment.md` | Blockers 1 + 8 | Phase 1 | **yes** |
| 3 | `phase-3-integration.md` | `.github/workflows/ci.yml`, `README.md`, `tests/integration/test_production_contract.py` | Blocker 7, end-to-end validation, scope sweep | Phases 2a–2d | no |

---

## How the checklist's critical path maps to these seven phases

`docs/production-checklist.md` §"Critical path" orders the work as **0 latency → 1 social → 2
Docker → 3 resource-exhaustion → hardening tail**. This schedule preserves every item but
re-groups by **file ownership**, which is what buys parallelism. Three deliberate regroupings:

- **Blocker 4 moves forward, from critical-path step 3 into Phase 1.** Two reasons. The async
  brand-voice fix is critical-path *step 1* and lives in the same file (`brandvoice.py`) as the
  SSRF fix, so splitting them means editing one small file twice. And the input caps change
  `schemas.py`, a frozen Phase-1 contract — the methodology is explicit that a shared-contract
  change belongs in the foundation phase, never on a parallel branch.
- **Issues #5 and #6 land in Phase 1, with the caps they gate.** Per the checklist's Sequencing
  section they gate the re-record that tight caps would force. See the note below — with the
  caps actually chosen they may force no re-record at all, but Phase 1 owns `tests/conftest.py`
  either way, so they belong there.
- **The hardening tail is parallelised, not deferred.** Blockers 5+6 (Phase 2c) and 8 (Phase 2d)
  touch files nothing else touches, so there is no reason to serialise them behind Step 2. Only
  Blocker 7's CI waits, because it must gate the finished state.

**The "decide the concurrency & memory model once, at step 1" instruction is honoured literally:**
Phase 1 freezes the browser-pool size, the render concurrency cap, and the rate limit as
`Settings` fields. Phases 2b and 2d implement *against those frozen numbers* rather than each
picking their own.

### One correction to the checklist's Sequencing section

The checklist asserts that capping `description` "truncates the long-copy golden events... and
misses every affected cassette". Measured against `tests/eval/golden/events.json`, the longest
golden values are **title 133 chars and description 517 chars**. Any sane cap sits well above
those, so **no cassette is invalidated and no re-record is needed**. Phase 1 states this as a hard
constraint (choose caps above the golden maxima; prove it with `make test-eval`). #5 and #6 remain
worth fixing — they are cheap and they are real — but they are not the blocking prerequisite the
checklist implies.

---

## Conventions shared by every phase

- **Quality gate:** `make check` (lint + type-check + test) must pass before **every** commit — no
  exceptions (`.claude/rules/testing.md`, `.claude/rules/commits.md`).
- **Pre-PR gate:** `make test-eval` (Layer 1 evals over the golden set) must pass before opening a
  PR for any change to a prompt, generator, response schema, or provider adapter. Phases 1, 2a, 2b
  and 2c all qualify.
- **Both gates are already green on `main`.** You are hardening a working service: if a gate goes
  red, you broke it. Never commit past a red gate, and never adjust a test to match new behaviour
  without confirming the behaviour is what the checklist asked for.
- **Commits:** `type(scope): description`, imperative, ≤ 72 chars, one logical change each.
  Scopes: `schemas`, `config`, `auth`, `api`, `orchestrator`, `providers`, `social`, `email`,
  `landing`, `poster`, `evals`, `tests`, `docs`, `repo`, `ci`.
- **Branch naming:** `feat/prod-phase-<id>-<short-name>` — the `prod-` prefix distinguishes this
  run from the merged build phases of the same number.
- **Review gate:** before opening a PR, spawn a review agent per `.claude/rules/review-gate.md`,
  pointing it at `docs/production-checklist.md` and the blocker your phase covers.
- **PRs:** draft, targeting `main`, plus the agent run report comment
  (`.claude/rules/pull-requests.md`).
- **Frozen after Phase 1** (no Step 2 or Step 3 phase edits these): `schemas.py`, `config.py`,
  `brandvoice.py`, `app.py`, `generators/base.py`, `tests/eval/golden/events.json`. A phase that
  believes it must change one of these must **stop and flag it** — editing a frozen contract on a
  parallel branch is the #1 merge conflict.
- **Stubs are inert no-ops, not raisers.** Unlike a greenfield build, this service must stay
  deployable at every phase boundary, so Phase 1's `browser.py` / `observability.py` /
  `ratelimit.py` stubs are pass-through no-ops marked `# Phase 2X stub — owner implements`. Only
  the designated owner implements one; a consumer never does.
- **Test mandate:** every feature commit ships a test; every bug fix ships a regression test that
  would have caught it.
- **Offline tests, always.** Content-bearing tests replay cassettes under
  `tests/eval/cassettes/<asset>/`. `PROMOKIT_RECORD=1` is for Phase 0 only and must never appear in
  CI. A missing cassette is a hard error signalling prompt drift, not a fallback.
- **Invariants that hold in every phase:** fail-soft (a failing generator yields `status:"error"`
  for that asset only, FR-9); determinism (pinned model + fixed temperature); no invented facts
  (EV-8/D2); provider keys server-side only, never in a response or a log (NFR-6).
- **Out-of-scope guardrails** from `docs/production-checklist.md` §"Explicitly out of scope" apply
  to every phase. Nobody adds a job queue, an object store, a metrics endpoint, Layer 2 evals, or
  persistence. If a phase seems to need one, stop and flag it.

## How to dispatch

1. Run Phase 0 (live key required); review the recorded numbers; merge.
2. Run Phase 1; review; merge to main.
3. Launch Phases 2a, 2b, 2c, 2d concurrently (separate branches, disjoint files); merge all four.
4. Run Phase 3. The service is then deployable: `make check` and `make test-eval` green in CI, the
   container builds, and the four-slot smoke test passes against a live key.
