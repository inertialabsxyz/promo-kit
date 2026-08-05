# Step 3 — Phase 3: Integration, cross-asset evals & docs

**Branch:** `feat/phase-3-integration`
**Depends on:** Phases 2a, 2b, 2c, 2d all merged to main
**Runs in parallel with:** nothing (final phase)

**Prompt:**

You are implementing the **final integration phase** of promo-kit. All four asset generators are
now complete. Your job is to validate the system end-to-end, add the cross-asset evals that span
every generator, prove the regenerate path against each real generator, write the deliverable
docs, and run a scope sweep against the spec's out-of-scope list. The full specification is in
`docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`. Before writing code, read:
**requirements FR-1, FR-6, FR-7, FR-9, §3 (In/Out of scope), §12 (Evaluation — EV-1, EV-8)** and
**architecture §4 (data flow), §11 (failure), §13 (phased delivery)**.

### Context (all prior phases are complete)

- **Phase 1** — frozen `schemas.py`, `config.py`, `providers/` (`LLMProvider`, `AnthropicProvider`,
  the `CassetteLLMProvider` record/replay, and the tiny `StubLLMProvider`), `auth.py`, `app.py`
  (both endpoints), `orchestrator.py` (concurrent fan-out with per-asset timeouts + fail-soft),
  `generators/base.py` + `REGISTRY`, `brandvoice.py`, the frozen golden set
  `tests/eval/golden/events.json`, and EV-6/EV-7 evals.
- **Cassettes** — Phases 2a/2b (and 2c's optional polish) recorded real LLM responses under
  `tests/eval/cassettes/<asset>/`. Your cross-asset evals **replay** them (they share the golden-set
  inputs and the frozen prompts, so the request keys already match). If replay reports a missing
  cassette, a prompt drifted — **flag it**; do not silently re-record another phase's cassette.
- **Phase 2a Social** — `generators/social.py`, EV-2 (IG ≤2200/≤30 tags, X ≤280).
- **Phase 2b Email** — `generators/email.py` + `templates/email/`, EV-4 (subject + valid HTML +
  unsubscribe placeholder).
- **Phase 2c Landing** — `generators/landing.py`, EV-3 (Event JSON-LD with name/startDate/location).
- **Phase 2d Poster** — `generators/poster.py` + `templates/poster/`, EV-5 (1080×1350, non-empty,
  no overflow).
- End-to-end today: `POST /promokit` returns all four slots `status:"ok"` with the fake provider;
  `POST /promokit/regenerate` dispatches to any single generator with a `tweakHint`.

The generator interface, schemas, registry, providers, and golden set are **frozen** — you consume
them; you do not modify them. If integration reveals a genuine contract defect, **stop and flag it**
rather than editing a frozen file on this branch.

### Your Task

1. **EV-1 — Structured output** (`tests/eval/test_ev1_structure.py`): over the full golden set,
   assert every asset returns well-formed, individually addressable fields for **all four** slots
   simultaneously (FR-6) — the whole-kit contract, not one asset in isolation.
2. **EV-8 — Fact grounding** (`tests/eval/test_ev8_grounding.py`): over the golden set, assert
   input facts (date/time, price, venue, names) appear **verbatim** across the generated assets and
   that no factual values are invented (D2). This is the primary trust check — cover social, email,
   landing, and poster text where applicable.
3. **End-to-end integration** (`tests/integration/test_promokit_e2e.py`): drive `POST /promokit`
   with the `CassetteLLMProvider` in replay mode and assert a fully-populated kit (all four
   `status:"ok"`); force a single generator to fail (a failing test double / `StubLLMProvider`) and
   confirm the other three still return (FR-9, re-validating EV-7 at the whole-system level); and
   exercise `POST /promokit/regenerate` for **each** asset
   (`social`, `email`, `landing`, `poster`) with a steering hint, confirming the dispatch reaches
   the real generator (this validates the regenerate soft-contract deferred from Phase 1).
4. **Docs** — write `README.md`: what promo-kit is, run/setup (`make install`, run the server),
   the `POST /promokit` and `POST /promokit/regenerate` contract (link architecture §5), auth,
   config/env, and the quality/eval gates. Keep it accurate to the shipped code.
5. **Scope sweep** — verify nothing out-of-scope crept in (requirements §3 "Out of scope",
   architecture §12): no persistence, no direct posting/sending/publishing, no analytics, no
   multi-tenant/billing. Note the result in the PR description.

### Do Not Touch

- `src/promokit/schemas.py`, `config.py`, `providers/**`, `generators/**`, `brandvoice.py`,
  `orchestrator.py`, `app.py`, `auth.py`, `templates/**` — **frozen / owned by prior phases**;
  read only. If you believe one is defective, flag it; do not edit it here.
- `tests/eval/golden/events.json` — **frozen**; read only.
- `tests/eval/cassettes/**` — recorded by earlier phases; **replay only**, do not re-record or edit
  (a missing/stale cassette is a flag, not a fix-here).
- `tests/eval/test_ev2/3/4/5/6/7_*.py` — owned by earlier phases; do not modify (you add only
  `test_ev1_*` and `test_ev8_*`).

### Verification

```bash
make install
make check
# → lint + mypy + full unit/integration suite pass, including test_promokit_e2e.py

make test-eval
# → ALL Layer 1 evals green: EV-1, EV-2, EV-3, EV-4, EV-5, EV-6, EV-7, EV-8
```

This phase's green `make check` + green `make test-eval` **is the spec's definition of done**
(requirements §12, all eight Layer 1 evals). Confirm `POST /promokit` returns a full four-asset kit
and `POST /promokit/regenerate` works for every asset. Do not add features beyond the spec (§3).
