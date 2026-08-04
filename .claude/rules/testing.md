# Testing & Quality

promo-kit is a Python (FastAPI) service. It takes an event's details and returns four editable
marketing assets — social copy, poster image, SEO landing content, email draft — as a JSON promo
kit. See `docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`.

## Makefile targets

```bash
make check       # CI gate: lint + type-check + test (must pass before every commit)
make lint        # ruff format --check + ruff check
make typecheck   # mypy over the package
make test        # all tests: unit + integration
make test-unit   # pytest tests/unit  (pure functions, no network/browser)
make test-eval   # pytest tests/eval  (Layer 1 deterministic contract evals over the golden set)
make test-quality # pytest tests/quality (Layer 2 rubric evals) — LIVE AND BILLED, run by hand
make eval-baseline # capture the accepted Layer 2 baseline — FREE AND OFFLINE (replays cassettes)
make eval-calibrate # prove the judge against null/positive controls — LIVE AND BILLED, but tiny
make fix         # ruff format + ruff check --fix (auto-fix safe issues)
```

`make check` is the hard pre-commit gate — it runs lint, type-check, and tests. Run it before
every commit. If it fails, diagnose and fix before continuing; never bypass it.

`make test-eval` is the **pre-PR** gate for any change touching a prompt, a generator, the
response schema, or a provider adapter. It runs the Layer 1 deterministic evals (below) over the
golden set. It is not in `make check` because it exercises the full pipeline (LLM + Playwright)
and is slower, but it must pass before opening a PR.

The LLM is pinned to a fixed model and low/fixed temperature so eval outputs are reproducible
(the determinism principle from requirements §12). External provider calls in tests are mocked or
recorded — the suite must run offline and must not depend on live LLM/network responses.

## Test mandate

Every feature commit must include at least one test for the new behaviour. Every bug fix must
include a regression test that would have caught the bug. These are not optional — a commit that
adds behaviour without a test, or fixes a bug without a regression test, is incomplete.

The evaluation methodology in requirements §12 is load-bearing: it is how output quality and the
fact-grounding trust guarantee (D2) are enforced. Any change that touches a generator, a prompt
template, the response contract, or the orchestrator **must** keep the relevant Layer 1 eval
green — and add a new assertion when it introduces new contract behaviour.

If a behaviour genuinely cannot be exercised without infrastructure that is unavailable in tests
(e.g. a real provider outage), document why in the PR description. This should be rare.

## Two test patterns

**Unit tests** — live in `tests/unit/`, importing the module under test. Use for any logic that
can be exercised without network or a browser: input validation (Pydantic models), landing-page
JSON-LD assembly, meta title/description construction, prompt building, social-length trimming,
config loading, cost/token accounting.

```python
# tests/unit/test_landing.py
from promokit.generators.landing import build_event_jsonld

def test_jsonld_includes_required_event_properties():
    ld = build_event_jsonld(title="Jazz Night", start="2026-08-01T19:00", venue="Main Hall")
    assert ld["@type"] == "Event"
    assert ld["name"] == "Jazz Night"
    assert ld["startDate"] == "2026-08-01T19:00"
    assert ld["location"]["name"] == "Main Hall"
```

**Integration tests** — live in `tests/integration/` and exercise the public API end-to-end
through FastAPI's `TestClient` / `httpx.AsyncClient`, with the LLM and poster renderer mocked or
recorded. Use for: `POST /promokit` and `POST /promokit/regenerate`, orchestrator fan-out and
partial-failure handling, auth rejection, and the response-contract shape.

```python
# tests/integration/test_api.py
def test_promokit_returns_all_four_asset_slots(client, auth_headers):
    resp = client.post("/promokit", json=VALID_EVENT, headers=auth_headers)
    assert resp.status_code == 200
    assets = resp.json()["assets"]
    assert set(assets) == {"social", "poster", "landing", "email"}
```

## Golden set & Layer 1 evals (`tests/eval/`)

A fixed set of ~15–20 representative event inputs lives in the repo (short/long copy, missing
optional fields, unusual characters, edge cases) and is run through the full pipeline. Layer 1
evals are objective, code-checkable assertions — no human or model judgment — mapping directly to
requirements §12:

| Eval | Asserts | Requirement |
|---|---|---|
| EV-1 Structured output | every asset returns well-formed, individually addressable fields | FR-6 |
| EV-2 Social sizing | each variant respects the platform's caption/hashtag limits (Instagram ≤2200 chars/≤30 tags, X ≤280 chars) | FR-2 |
| EV-3 Landing JSON-LD | valid schema.org `Event` with `name`, `startDate`, `location` present | FR-4 |
| EV-4 Email contract | subject + valid HTML body + unsubscribe placeholder | FR-5, NFR-7 |
| EV-5 Poster render | renders at declared dimensions, non-empty, text does not clip/overflow | FR-3 |
| EV-6 Input validation | malformed/incomplete requests return a structured 400, never a 500 | FR-10 |
| EV-7 Partial results | with one generator forced to fail, the others still return; failed asset reports `status:"error"` | FR-9 |
| EV-8 Fact grounding | input facts (date/time, price, venue, names) appear verbatim; no invented values | D2 |

Layer 3 (production metrics) is described in requirements §12; it needs the host to report usage
back and is not part of any gate here.

## Layer 2 quality evals (`tests/quality/`)

Rubric-based LLM-as-judge over the golden set. **EV-10** (copy quality) and **EV-11** (regeneration
steering) are implemented. **EV-9** (brand-voice fit) is not: it scores output against the host's
supplied example posts, and the golden set has none — choosing the culture centre's best posts is
an adoption-stage decision for the centre, not an engineering gap.

Run `make test-quality` **before shipping any change to a prompt, a generator's authoring logic,
or the pinned model.** That is the trigger requirements §12 records for this layer. It is not in
`make check` or `make test-eval`, and it is not in CI.

**The judging is billed; the generation mostly isn't.** Keep them separate — conflating them costs
money for nothing:

- **The baseline is free.** It is the judged assets under the *accepted* prompts, which the Layer 1
  cassettes already record. `make eval-baseline` replays them — no key, byte-reproducible.
- **Candidates are usually free.** A prompt change misses every cassette, forcing a re-record for
  Layer 1 anyway; that record pass is the live generation, and replay gets the output for free.
- **The judge call is irreducibly live** — it reads a pair no cassette contains.

Two guards keep the billed part deliberate: it lives outside `tests/eval/` so `make test-eval`
cannot reach it, and every test skips unless `PROMOKIT_QUALITY=1`, which only `make test-quality`
sets.

**Capture the baseline *before* re-recording cassettes.** A re-record replaces the accepted output
with the output under test, so a baseline captured after it compares the change to itself and
passes vacuously. Sequence: capture baseline → change prompt → re-record → judge.

Design rules for anything added to this layer:

- **Pairwise, not absolute.** Absolute rubric scores drift between runs by more than the effect
  being measured. Ask "which of these two is better?" and store baseline *outputs*, not scores.
- **The judge is content; the gate is code.** `judge.py` returns a preference and a reason;
  `gate.py` owns every threshold and the pass/fail. Never let the model decide the outcome.
- **Cancel position bias.** Presentation order is fixed by a hash of the comparison id, so it is
  stable across runs but roughly half-swapped across a set. Undo the swap before returning.
- **Ties are excluded, not split** — a tie is evidence of no difference, not half a win.
- **Regenerate the baseline only after a change is reviewed and accepted.** Rebuilding it from the
  code under test makes the gate compare a thing to itself and pass vacuously.

The judge itself needs periodic calibration against human judgement (§12). A judge nobody has
checked has only moved the trust problem, not solved it.

## What to test at each layer

| Layer | Pattern | Example |
|---|---|---|
| Pure helpers (validation, JSON-LD, prompt building, trimming) | Unit test in `tests/unit/` | `build_event_jsonld`, social length trim |
| Input validation (Pydantic) | Unit; assert malformed input yields a clean 400 | missing title/description |
| API contract + auth | Integration via `TestClient` | `POST /promokit`, `401` on bad key |
| Orchestrator fan-out & partial failure | Integration; force one generator to fail | EV-7 |
| Generators (social/email/landing/poster) | Integration through the API with LLM/renderer mocked | per-asset slot shape |
| Poster rendering | Integration; assert PNG dimensions + non-empty + no overflow | EV-5 |
| Determinism / fact grounding | Eval over the golden set with pinned model + fixed temperature | EV-8 |

## Lint & types

`make lint` runs `ruff format --check` and `ruff check`; `make typecheck` runs `mypy`. Fix
warnings rather than silencing them. If a targeted `# noqa: <rule>` or `# type: ignore[<code>]`
is genuinely required, attach a one-line comment explaining why. Never disable ruff or mypy
globally at the module or package level.
</content>
