# Step 1 — Phase 1: Foundation & Frozen Contracts

**Branch:** `feat/phase-1-foundation`
**Depends on:** nothing (first phase)
**Runs in parallel with:** nothing (single agent; must merge before Step 2)

**Prompt:**

You are implementing Phase 1 (the foundation) of **promo-kit**, a stateless FastAPI service that
turns an event's details into four editable marketing assets. The full specification is in
`docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`. Before writing any code,
read: **architecture §1–§5** (overview, components, data flow, API), **§6** (sync execution),
**§10–§11** (security, failure handling), and **requirements FR-1, FR-6, FR-9, FR-10, NFR-1,
NFR-3, NFR-6, EV-6, EV-7**.

Your job is to build the app skeleton and **freeze the shared contracts** every later phase
compiles against, then **stub** the four asset generators so parallel agents can implement them
independently. You implement **no real asset generation** — every generator is a stub that
raises `NotImplementedError`.

The project is already scaffolded: `pyproject.toml` (deps declared), `Makefile` (`make check`,
`make test`, `make test-eval`, `make install`), `uv.lock`, `src/promokit/__init__.py`, and empty
`tests/unit`, `tests/integration`, `tests/eval` dirs. Do **not** re-scaffold tooling.

### Context (what exists / what the system does today)

- `src/promokit/__init__.py` — empty package.
- `tests/unit/test_smoke.py` — a trivial passing smoke test.
- `make check` passes on an empty project. The service does nothing yet: no endpoints, no models.
- Dependencies already declared: `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`,
  `anthropic`, `playwright`, `structlog`, `httpx`; dev: `pytest`, `pytest-asyncio`, `ruff`,
  `mypy` (strict). `[tool.ruff.lint]` selects `E,F,I,UP,B`; line length 100.

### Your Task

Implement per the referenced spec sections. Keep everything strictly typed (mypy strict).

**Part A — Frozen shared contracts** (these are FROZEN after this phase — no later phase edits them):

1. **`src/promokit/schemas.py`** — Pydantic v2 models mirroring **architecture §5** exactly:
   - `EventIn`: `title` (required), `description` (required), `imageUrl?`, `category?`,
     `eventDate?` (ISO 8601 string), `venue?`, `price?`. Required-field enforcement drives EV-6.
   - `Options`: `platforms: list[str] = ["instagram", "x"]`, `brandVoiceExamples: list[str] = []`.
   - `PromoKitRequest`: `event: EventIn`, `options: Options = Options()`.
   - Per-asset result models, each with `status: Literal["ok", "error"]` and an optional
     `message: str | None` for the error case (fail-soft, FR-9):
     - `SocialVariant`: `variant` (`announce`|`mid`|`lastcall`), `platform`, `text`.
     - `SocialAsset`: `status`, `variants: list[SocialVariant]`, `message?`.
     - `PosterAsset`: `status`, `imageUrl?`, `templateId?`, `message?`.
     - `LandingAsset`: `status`, `metaTitle?`, `metaDescription?`, `bodyHtml?`,
       `jsonLd: dict | None`, `message?`.
     - `EmailAsset`: `status`, `subject?`, `bodyHtml?`, `message?`.
   - `Assets`: `social`, `poster`, `landing`, `email`.
   - `PromoKitResponse`: `generatedAt` (ISO 8601 string), `assets: Assets`.
   - `RegenerateRequest`: `asset: Literal["social","poster","landing","email"]`, `event: EventIn`,
     `options` carrying an optional `tweakHint: str | None` plus the same `platforms` /
     `brandVoiceExamples` fields (architecture §5 regenerate shape).
   - `ErrorResponse`: `error: str`, `details: ...` (the structured 400 body, EV-6 / architecture §5).

2. **`src/promokit/config.py`** — `pydantic-settings` `Settings` (NFR-3): `provider` (default
   `"anthropic"`), `model`, `temperature` (low/fixed for determinism, requirements §12),
   `api_key` (server auth), per-asset timeout seconds, default `platforms`, poster template dir.
   Load from env; never log secret values (NFR-6).

3. **`src/promokit/providers/`** — the swappable LLM layer (architecture §3 "Provider adapters"):
   - `providers/llm.py`: an `LLMProvider` `Protocol` with an async completion method
     (system prompt + user content → text + token usage). Include a concrete `AnthropicProvider`
     using `AsyncAnthropic`, pinned to `Settings.model` and fixed temperature (§12).
   - `providers/cassette.py`: a **`CassetteLLMProvider`** (record/replay) — the default **offline**
     provider for content-bearing generator and eval tests. In **replay mode** (default; used by
     `make check` and `make test-eval`) it looks up a recorded response by a deterministic key
     derived from the request (model + temperature + system + user content) and **never touches the
     network**; a missing cassette is a **hard error** (a changed prompt must be re-recorded — this
     is the signal, not a silent fallback). In **record mode** (guarded by an env flag, e.g.
     `PROMOKIT_RECORD=1`) it calls the configured real provider once and writes the cassette.
     Cassettes are committed under `tests/eval/cassettes/<asset>/`. This gives **real model output
     frozen for bit-reproducibility** (requirements §12; testing rule "must run offline, must not
     depend on live responses"). Create the `tests/eval/cassettes/` directory and its loader;
     **the actual cassette files are recorded by each Phase 2 generator owner** (generators are
     stubs now, so there is nothing to record yet).
   - `providers/stub.py`: a tiny deterministic **`StubLLMProvider`** returning trivial fixed text —
     used **only** where the LLM content is irrelevant (orchestrator fail-soft / EV-7, contract
     shape). It must not hit the network.
   - A factory `get_llm_provider(settings)` selecting the provider by config/env
     (`anthropic` | `cassette` | `stub`).

4. **`src/promokit/generators/base.py`** — the FROZEN generator interface + registry:
   - A `Generator` `Protocol`: attribute `asset: str` and
     `async def generate(self, event: EventIn, options: Options, hint: str | None = None) -> <its AssetModel>`.
     On success it returns its typed asset model with `status="ok"`; on failure it **raises** —
     the orchestrator turns the exception into a `status="error"` asset.
   - A `REGISTRY: dict[str, Generator]` mapping `"social"|"poster"|"landing"|"email"` to the
     generator instances. Import the four stub classes (Part C) and register them here. Later
     phases implement the stub bodies; **they do not touch this registry**.

5. **`src/promokit/brandvoice.py`** — `resolve_brand_voice(examples: list[str]) -> list[str]`
   (FR-8). Pasted text passes through unchanged (reliable base path); any entry that is a URL is
   fetched with `httpx` and its text extracted (opt-in enrichment). Unreachable/failed URLs are
   **skipped, not fatal** (graceful degradation, FR-8/FR-9). Social and Email consume this.

**Part B — App, auth, orchestrator (real, not stubbed):**

6. **`src/promokit/auth.py`** — API-key/token auth dependency reading the `Authorization` header;
   reject missing/invalid with `401` (NFR-6, architecture §5). Never echo the key.

7. **`src/promokit/orchestrator.py`**:
   - `build_promo_kit(request, provider) -> PromoKitResponse`: fan out to all four generators
     **concurrently** via `asyncio.gather`, **each with its own timeout** (config). A generator
     that raises or times out becomes that asset's `status="error"` object; siblings still return
     (FR-9, EV-7, architecture §4/§11). Overall response is always assembled.
   - `regenerate(request, provider) -> <asset model>`: dispatch to the single generator named by
     `request.asset` through `REGISTRY`, passing `tweakHint` as `hint` (FR-7). Same fail-soft
     wrapping. This is the whole regenerate implementation — no separate phase.

8. **`src/promokit/app.py`** — FastAPI app (architecture §5, §6 synchronous mode):
   - `POST /promokit` → always `200` with the assembled kit (per-asset errors inline).
   - `POST /promokit/regenerate` → the single regenerated asset object.
   - Pydantic validation errors → structured **`400`** `{error, details}`, never a `500`
     (EV-6, FR-10). Auth failure → `401`. A health endpoint for readiness.
   - Wire the provider via dependency injection so tests can inject `StubLLMProvider` (Phase 1) or
     `CassetteLLMProvider` (Phase 2+).

**Part C — Stub every later generator** (prevents merge conflicts; parallel agents own these files):

9. Create each generator file with the class implementing the `Generator` interface but whose
   `generate` body raises — mark each so its owner knows it is theirs:
   - `src/promokit/generators/social.py` → `raise NotImplementedError("Phase 2a: social")`
   - `src/promokit/generators/email.py` → `raise NotImplementedError("Phase 2b: email")`
   - `src/promokit/generators/landing.py` → `raise NotImplementedError("Phase 2c: landing")`
   - `src/promokit/generators/poster.py` → `raise NotImplementedError("Phase 2d: poster")`
   Each `// Phase 2x stub — owner implements`. They are registered in `base.py` so `/promokit`
   already returns four `status:"error"` slots end-to-end.

**Part D — Golden set + the evals this phase owns:**

10. **`tests/eval/golden/events.json`** — the FROZEN golden set: ~15–20 representative event
    inputs (requirements §12 "Golden set"): short/long titles & descriptions, missing optional
    fields, unusual characters, edge cases. Later phases read it; none edit it.
11. **`tests/eval/test_ev6_validation.py`** (EV-6): malformed/incomplete requests (missing
    `title`/`description`, wrong types) return a structured `400`, never a `500`.
12. **`tests/eval/test_ev7_partial.py`** (EV-7): with one generator forced to fail (inject a
    failing test double), the other slots still return `status:"ok"`-shaped objects and the failed
    asset reports `status:"error"`.
13. Integration tests in `tests/integration/` for: `POST /promokit` returns exactly the four
    asset slots (`{social, poster, landing, email}`); `401` on bad/missing key; `400` on invalid
    body. Use `TestClient`/`httpx.AsyncClient` with the `StubLLMProvider` injected (all generators
    are stubs that raise before any LLM call, so content is irrelevant here).

### Do Not Touch

- `src/promokit/generators/social.py|email.py|landing.py|poster.py` — leave as **stubs**; the
  Phase 2 owners implement the bodies. (You create them as stubs; you do not implement them.)
- `templates/poster/**`, `templates/email/**` — do not exist yet; Phases 2d / 2b own them.
- `pyproject.toml`, `Makefile`, `uv.lock` — already scaffolded; do not modify unless a genuinely
  missing dependency blocks you (flag it in the commit message if so).
- `docs/**`, `.claude/**` — read-only source of truth.

### Verification

```bash
make check                       # → lint + mypy(strict) + tests all pass
make test-eval                   # → EV-6 and EV-7 pass (offline; StubLLMProvider, no cassettes yet)
```

Confirm end-to-end with the app (fake provider, valid key):
- `POST /promokit` with a valid event → `200`; `assets` has exactly `social, poster, landing,
  email`; every slot is `status:"error"` (stubs raise `NotImplementedError`) — this proves the
  fan-out, fail-soft wrapping, and response contract are live.
- `POST /promokit` with no `title` → `400` structured `{error, details}` (never `500`).
- Any endpoint with a bad/missing key → `401`.
- `POST /promokit/regenerate` `{asset:"social", ...}` → `200` with a single asset object,
  `status:"error"` for now (dispatch works; generator is a stub).

Do not implement any real asset generation beyond the stubs. The four `generators/*.py` bodies
must still raise `NotImplementedError` when you hand off.
