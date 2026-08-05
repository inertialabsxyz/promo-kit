# Step 2c — Phase 2c: Landing content generator

**Branch:** `feat/phase-2c-landing`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2a (Social), 2b (Email), 2d (Poster)

**Prompt:**

You are implementing the **SEO landing-content generator** of promo-kit. The full specification is
in `docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`. Before writing code, read:
**requirements FR-4** (landing content + schema.org Event JSON-LD), **FR-7** (regeneration hint),
**EV-3** (landing structured data), **EV-8** (fact grounding); and **architecture §7 "Landing"**.
Your scope is *only* the landing generator and its tests. This asset is **deterministic assembly**;
LLM polish of the body copy is optional enrichment that must degrade gracefully.

### Context (what Phase 1 delivered — you can rely on this)

- `src/promokit/schemas.py` (**frozen**) — `EventIn`, `Options`, and
  `LandingAsset{status, metaTitle?, metaDescription?, bodyHtml?, jsonLd, message?}`. Your generator
  returns a `LandingAsset` with `status="ok"`.
- `src/promokit/generators/base.py` (**frozen**) — the `Generator` interface
  (`async def generate(event, options, hint=None) -> LandingAsset`) and the `REGISTRY` that already
  registers your class. Keep name/signature stable.
- `src/promokit/generators/landing.py` — **your stub**, currently
  `raise NotImplementedError("Phase 2c: landing")`. Yours to implement.
- `src/promokit/providers/` (**frozen**) — `LLMProvider`, real `AnthropicProvider`, the
  `CassetteLLMProvider` (record/replay), and the tiny `StubLLMProvider`. Use a provider **only** for
  optional body-copy polish; the deterministic base path must work with the LLM disabled and needs
  no provider in tests.
- The orchestrator wraps exceptions into `status:"error"`; on unrecoverable failure, **raise**.

### Your Task

Implement `src/promokit/generators/landing.py` per **architecture §7 "Landing"** and **FR-4**:

1. **Deterministic assembly (base path, no LLM required):**
   - `metaTitle` / `metaDescription` from title + category + date.
   - `bodyHtml` from the event description.
   - `jsonLd` — a **schema.org `Event`** object built from available fields: `name`, `startDate`,
     `location`, `image`, `offers` (only from fields actually present). `name`, `startDate`, and
     `location` must be present when the corresponding inputs exist (EV-3).
2. **Optional enrichment (opt-in, graceful):** if configured/available, use the `LLMProvider` to
   polish the body copy. If the provider is unavailable or fails, fall back to the deterministic
   body — enrichment must never break the base path.
3. Apply the optional steering `hint` (FR-7) to the (optional) copy polish when present.
4. Never invent facts — date/time, price, venue, names come straight from the input; do not
   fabricate missing optional fields (EV-8, D2). The JSON-LD contains only real values.
5. Provide a pure helper (e.g. `build_event_jsonld(...)`) so the JSON-LD assembly is unit-testable
   without the pipeline (matches the testing rule's example).

Tests (offline; deterministic assembly needs no provider):
- `tests/unit/test_landing.py` — `build_event_jsonld` yields `@type:"Event"` with `name`,
  `startDate`, `location` when inputs are present; meta title/description construction; graceful
  fallback when optional fields are missing.
- `tests/eval/test_ev3_landing.py` (**EV-3**) — over the golden set, assert valid schema.org
  `Event` JSON-LD with required properties (`name`, `startDate`, `location`) present. The
  deterministic assembly needs no provider, so EV-3 requires no cassettes.
- If you test the **optional** LLM polish path, use the `CassetteLLMProvider` in replay mode and
  record its cassettes under `tests/eval/cassettes/landing/` (`PROMOKIT_RECORD=1`, commit them).
  The base-path tests must still pass with the LLM disabled.

### Do Not Touch

- `src/promokit/schemas.py`, `config.py`, `providers/**`, `generators/base.py`,
  `brandvoice.py` — **frozen**; read only.
- `src/promokit/generators/social.py|email.py|poster.py` — other phases; leave as stubs.
- `src/promokit/orchestrator.py`, `app.py`, `auth.py` — read only.
- `tests/eval/golden/events.json` — **frozen**; read only.
- `tests/eval/cassettes/{social,email}/**` — other phases' cassettes; you own only
  `tests/eval/cassettes/landing/` (if you test the optional polish path).
- `tests/eval/test_ev2/4/5/1/8_*.py` — other phases own those.

### Verification

```bash
make check
# → lint + mypy + tests pass; test_landing.py green

make test-eval
# → EV-3 (test_ev3_landing.py) green: valid Event JSON-LD with name/startDate/location for golden events
```

Confirm `src/promokit/generators/landing.py` no longer raises `NotImplementedError`, and a
`POST /promokit` returns a `landing` slot with `status:"ok"`, meta fields, body HTML, and Event
JSON-LD. The deterministic base path must work with the LLM disabled. Do not implement social,
email, or poster.
