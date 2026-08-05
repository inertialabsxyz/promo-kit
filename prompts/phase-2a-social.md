# Step 2a — Phase 2a: Social generator

**Branch:** `feat/phase-2a-social`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2b (Email), 2c (Landing), 2d (Poster)

**Prompt:**

You are implementing the **Social copy generator** of promo-kit. The full specification is in
`docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`. Before writing code, read:
**requirements FR-2** (social copy + the per-platform hard limits), **FR-7** (regeneration hint),
**FR-8** (brand voice), **EV-2** (social sizing), **EV-8** (fact grounding); and **architecture
§7 "Social"**. Your scope is *only* the social generator and its tests — you implement one file's
body plus tests. Do not touch any other generator, the schemas, the orchestrator, or the registry.

### Context (what Phase 1 delivered — you can rely on this)

- `src/promokit/schemas.py` (**frozen**) — `EventIn`, `Options` (`platforms`, `brandVoiceExamples`),
  `SocialVariant{variant, platform, text}`, and `SocialAsset{status, variants, message?}`. Your
  generator returns a `SocialAsset` with `status="ok"`.
- `src/promokit/generators/base.py` (**frozen**) — the `Generator` interface
  (`asset: str`; `async def generate(event, options, hint=None) -> SocialAsset`) and the `REGISTRY`
  that **already imports and registers your class**. Keep the class name and signature stable.
- `src/promokit/generators/social.py` — **your stub**, currently
  `raise NotImplementedError("Phase 2a: social")`. This file is yours to implement.
- `src/promokit/providers/` (**frozen**) — the `LLMProvider` protocol, the real `AnthropicProvider`
  (pinned model + fixed temperature), the `CassetteLLMProvider` (record/replay), and the tiny
  `StubLLMProvider`. Your generator receives a provider by injection. **Content-bearing tests use
  the `CassetteLLMProvider` in replay mode** so the suite runs offline and reproducibly — record
  your cassettes once (see task 6) and commit them; CI only ever replays.
- `src/promokit/brandvoice.py` (**frozen**) — `resolve_brand_voice(examples)`; call it to turn
  `options.brandVoiceExamples` into few-shot text (FR-8).
- The orchestrator already wraps exceptions into `status:"error"` — so on unrecoverable failure,
  **raise**; do not build the error object yourself.

### Your Task

Implement `src/promokit/generators/social.py` per **architecture §7 "Social"** and **FR-2**:

1. Build the prompt from: system instructions + brand-voice few-shot (via `resolve_brand_voice`) +
   event details + per-platform length/format rules. Call the injected `LLMProvider`.
2. Produce the three cadence variants — **announce → mid → lastcall** — for each requested platform
   in `options.platforms` (default Instagram + X).
3. Enforce the **EV-2 hard limits** in deterministic code (not left to the LLM): **Instagram** ≤
   2,200 characters and ≤ 30 hashtags; **X** ≤ 280 characters total (hashtags and links count
   toward the 280). Trim/rebuild to fit — the returned text must always satisfy the limit.
4. Apply the optional steering `hint` (FR-7) when present (e.g. "more playful") by folding it into
   the prompt.
5. Never invent facts — event date/time, price, venue, names must appear as given, verbatim
   (EV-8, D2). Do not fabricate values for missing optional fields.

6. **Record cassettes:** with `PROMOKIT_RECORD=1` and a real key, run your social generation over
   the golden set once against the configured real provider (Anthropic by default) to write
   cassettes under `tests/eval/cassettes/social/`; **commit them**. Every content-bearing test then
   runs in replay mode — offline and reproducible. Re-record only when you change the social prompt.

Tests (offline; `CassetteLLMProvider` in replay for LLM-backed cases):
- `tests/unit/test_social.py` — the length/hashtag trimming logic as a pure unit test (X 280, IG
  2200/30), variant/platform matrix, hint folding. (Trimming is deterministic code — no provider
  needed; feed it representative strings.)
- `tests/integration/test_social_api.py` — `POST /promokit` returns a well-formed `social` slot
  with the announce/mid/lastcall variants per platform; `POST /promokit/regenerate {asset:"social"}`
  applies a hint. Uses the replayed cassettes.
- `tests/eval/test_ev2_social.py` (**EV-2**) — over the golden set (`tests/eval/golden/events.json`),
  replay cassettes and assert every Instagram variant ≤ 2,200 chars and ≤ 30 hashtags, every X
  variant ≤ 280 chars.

### Do Not Touch

- `src/promokit/schemas.py`, `config.py`, `providers/**`, `generators/base.py`,
  `brandvoice.py` — **frozen**; read only.
- `src/promokit/generators/email.py|landing.py|poster.py` — other phases' domains; leave as stubs.
- `src/promokit/orchestrator.py`, `app.py`, `auth.py` — Phase 1's; read only.
- `tests/eval/golden/events.json` — **frozen** golden set; read only.
- `tests/eval/cassettes/{email,landing}/**` — other phases' cassettes; you own only
  `tests/eval/cassettes/social/`.
- Do not create `tests/eval/test_ev3/4/5/1/8_*.py` — other phases own those.

### Verification

```bash
make check
# → lint + mypy + tests pass; test_social.py green

make test-eval
# → EV-2 (test_ev2_social.py) green: every IG variant <=2200 chars/<=30 tags, every X variant <=280
```

Confirm `src/promokit/generators/social.py` no longer raises `NotImplementedError`, and that a
`POST /promokit` returns a `social` slot with `status:"ok"` and three variants per requested
platform. Do not implement email, landing, or poster.
