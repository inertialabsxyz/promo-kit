# Step 2b — Phase 2b: Email generator

**Branch:** `feat/phase-2b-email`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2a (Social), 2c (Landing), 2d (Poster)

**Prompt:**

You are implementing the **Email draft generator** of promo-kit. The full specification is in
`docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`. Before writing code, read:
**requirements FR-5** (email draft), **FR-7** (regeneration hint), **FR-8** (brand voice), **EV-4**
(email contract), **NFR-7** (unsubscribe/compliance), **EV-8** (fact grounding); and **architecture
§7 "Email"**. Your scope is *only* the email generator, its HTML template, and its tests. promo-kit
**never sends** — you emit a draft only.

### Context (what Phase 1 delivered — you can rely on this)

- `src/promokit/schemas.py` (**frozen**) — `EventIn`, `Options`, and
  `EmailAsset{status, subject?, bodyHtml?, message?}`. Your generator returns an `EmailAsset` with
  `status="ok"`.
- `src/promokit/generators/base.py` (**frozen**) — the `Generator` interface
  (`async def generate(event, options, hint=None) -> EmailAsset`) and the `REGISTRY` that already
  registers your class. Keep name/signature stable.
- `src/promokit/generators/email.py` — **your stub**, currently
  `raise NotImplementedError("Phase 2b: email")`. Yours to implement.
- `src/promokit/providers/` (**frozen**) — `LLMProvider`, real `AnthropicProvider`, the
  `CassetteLLMProvider` (record/replay), and the tiny `StubLLMProvider`. **Content-bearing tests use
  the `CassetteLLMProvider` in replay mode** — record your cassettes once (task 6) and commit them;
  CI only replays, offline and reproducibly.
- `src/promokit/brandvoice.py` (**frozen**) — `resolve_brand_voice(examples)` for few-shot voice
  (FR-8).
- The orchestrator wraps exceptions into `status:"error"`; on unrecoverable failure, **raise**.

### Your Task

Implement `src/promokit/generators/email.py` per **architecture §7 "Email"**, **FR-5**, **NFR-7**:

1. Use the injected `LLMProvider` to produce a **subject line** + an **email body** from the event
   (brand voice via `resolve_brand_voice`, FR-8).
2. Wrap the LLM body in an HTML template with header/footer and an **`{{unsubscribe}}` placeholder**
   the host/ESP fills — promo-kit sends nothing (NFR-7). Put the template under
   `templates/email/` (owned by you) and load it via config where appropriate.
3. The returned `bodyHtml` must be **valid HTML** and must contain the unsubscribe placeholder
   (EV-4). Subject must be non-empty.
4. Apply the optional steering `hint` (FR-7) into the prompt when present.
5. Never invent facts — date/time, price, venue, names appear verbatim; missing optional fields are
   not fabricated (EV-8, D2).

6. **Record cassettes:** with `PROMOKIT_RECORD=1` and a real key, run email generation over the
   golden set once against the configured real provider to write cassettes under
   `tests/eval/cassettes/email/`; **commit them**. Tests then replay offline. Re-record only when
   you change the email prompt.

Tests (offline; `CassetteLLMProvider` in replay):
- `tests/unit/test_email.py` — template wrapping produces valid HTML containing `{{unsubscribe}}`;
  subject present; hint folding. (Template wrapping is deterministic — no provider needed.)
- `tests/eval/test_ev4_email.py` (**EV-4**) — over the golden set, replay cassettes and assert each
  email has a subject, a valid (parseable) HTML body, and the unsubscribe placeholder.

### Do Not Touch

- `src/promokit/schemas.py`, `config.py`, `providers/**`, `generators/base.py`,
  `brandvoice.py` — **frozen**; read only.
- `src/promokit/generators/social.py|landing.py|poster.py` — other phases; leave as stubs.
- `templates/poster/**` — Phase 2d's domain.
- `src/promokit/orchestrator.py`, `app.py`, `auth.py` — read only.
- `tests/eval/golden/events.json` — **frozen**; read only.
- `tests/eval/cassettes/{social,landing}/**` — other phases' cassettes; you own only
  `tests/eval/cassettes/email/`.
- `tests/eval/test_ev2/3/5/1/8_*.py` — other phases own those.

### Verification

```bash
make check
# → lint + mypy + tests pass; test_email.py green

make test-eval
# → EV-4 (test_ev4_email.py) green: subject + valid HTML body + {{unsubscribe}} for every golden event
```

Confirm `src/promokit/generators/email.py` no longer raises `NotImplementedError`, and a
`POST /promokit` returns an `email` slot with `status:"ok"`, a subject, and an HTML body carrying
the unsubscribe placeholder. Do not implement social, landing, or poster.
