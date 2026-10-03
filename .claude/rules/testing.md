# Testing & Quality

promo-kit is a Python (FastAPI) service. Its input is the details of an event. Its output is a
JSON promo kit with four editable marketing assets: social copy, a poster image, SEO landing
content, and an email draft. See `docs/promo-kit-requirements.md` and `docs/promo-kit-architecture.md`.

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

`make check` is the mandatory gate before each commit. It runs lint, type-check, and tests. Run
it before each commit. If it fails, find the cause and repair it before you continue. Do not
bypass it.

`make test-eval` is the gate before a PR. It applies to each change to a prompt, a generator, the
response schema, or a provider adapter. It runs the Layer 1 deterministic evals (see below) over
the golden set. It is not part of `make check` because it runs the full pipeline (LLM and
Playwright) and is slower. But it must pass before you open a PR.

The LLM uses a fixed model and a low, fixed temperature. Thus, the eval output is reproducible.
This is the determinism principle of requirements §12. Tests must use mocks or recordings for
calls to external providers. The tests must run offline. They must not use live LLM or network
responses.

## Test mandate

Each feature commit must include a minimum of one test for the new behaviour. Each bug fix must
include a regression test that finds the bug. These rules are mandatory. A commit that adds
behaviour without a test is not complete. A bug fix without a regression test is not complete.

The evaluation method in requirements §12 is very important. It enforces the quality of the
output and the fact-grounding trust guarantee (D2). A change can touch a generator, a prompt
template, the response contract, or the orchestrator. For each of these changes, the applicable
Layer 1 eval **must** pass. If the change adds new contract behaviour, add a new assertion.

Sometimes a test needs infrastructure that is not available in tests, for example a real
provider outage. If so, write the reason in the PR description. This must not occur frequently.

## Two test patterns

**Unit tests** are in `tests/unit/`. They import the module that they test. Use them for logic
that you can test without a network or a browser. Examples:

- input validation (Pydantic models)
- the assembly of the landing-page JSON-LD
- the construction of the meta title and meta description
- prompt building
- the trim of social copy to the length limit
- the loading of configuration
- the count of cost and tokens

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

**Integration tests** are in `tests/integration/`. They test the public API from end to end
through the FastAPI `TestClient` or `httpx.AsyncClient`. The LLM and the poster renderer are
mocks or recordings. Use integration tests for these items:

- `POST /promokit` and `POST /promokit/regenerate`
- the concurrent run of the generators in the orchestrator, and partial failure
- the rejection of bad authentication
- the shape of the response contract

```python
# tests/integration/test_api.py
def test_promokit_returns_all_four_asset_slots(client, auth_headers):
    resp = client.post("/promokit", json=VALID_EVENT, headers=auth_headers)
    assert resp.status_code == 200
    assets = resp.json()["assets"]
    assert set(assets) == {"social", "poster", "landing", "email"}
```

## Golden set & Layer 1 evals (`tests/eval/`)

The repository contains a fixed set of about 15–20 typical event inputs. The set includes short
and long copy, missing optional fields, unusual characters, and edge cases. The full pipeline
processes each input. Layer 1 evals are objective assertions that code can examine. They do not
use a person or a model to make a decision. They agree directly with requirements §12:

| Eval | Asserts | Requirement |
|---|---|---|
| EV-1 Structured output | Each asset returns fields that are correctly formed. You can address each field independently. | FR-6 |
| EV-2 Social sizing | Each variant obeys the caption and hashtag limits of its platform (Instagram ≤2200 chars/≤30 tags, X ≤280 chars). | FR-2 |
| EV-3 Landing JSON-LD | The output is a valid schema.org `Event`, with `name`, `startDate`, and `location`. | FR-4 |
| EV-4 Email contract | The output has a subject, a valid HTML body, and an unsubscribe placeholder. | FR-5, NFR-7 |
| EV-5 Poster render | The poster has the declared dimensions and is not empty. The text does not clip or overflow. | FR-3 |
| EV-6 Input validation | A request that is malformed or not complete returns a structured 400, never a 500. | FR-10 |
| EV-7 Partial results | If one generator is forced to fail, the other generators still return. The failed asset shows `status:"error"`. | FR-9 |
| EV-8 Fact grounding | The input facts (date/time, price, venue, names) are in the output exactly as given. The output has no invented values. | D2 |

Requirements §12 describes Layer 3 (production metrics). Layer 3 needs the host to send usage
data back. It is not part of a gate in this repository.

## Layer 2 quality evals (`tests/quality/`)

Layer 2 uses an LLM as a judge, with a rubric, over the golden set. **EV-10** (copy quality) and
**EV-11** (regeneration steering) have an implementation. **EV-9** (brand-voice fit) does not.
EV-9 compares the output to example posts from the host, and the golden set has no example posts.
The culture centre must select its best posts when it adopts the service. This is a decision for
the centre, not a gap in the engineering.

Run `make test-quality` **before you ship a change to a prompt, to the authoring logic of a
generator, or to the pinned model.** Requirements §12 records this trigger for this layer. It is
not part of `make check` or `make test-eval`, and it is not part of CI.

**The judge costs money. The generation usually does not.** Keep them separate, because a
combination costs money for no result:

- **The baseline is free.** The baseline is the judged assets under the *accepted* prompts. The
  Layer 1 cassettes already contain these assets. `make eval-baseline` replays them. It needs no
  key, and its output is the same, byte for byte, each time.
- **Candidates are usually free.** A prompt change does not agree with any cassette. Thus, you
  must record the Layer 1 cassettes again. That record pass is the live generation, and the
  replay then gives the output at no cost.
- **The judge call is always live** because it reads a pair that no cassette contains.

Two guards make sure that the billed part runs only when you decide to run it:

- It is outside `tests/eval/`, so `make test-eval` cannot run it.
- Each test skips unless `PROMOKIT_QUALITY=1`. Only `make test-quality` sets this variable.

**Capture the baseline *before* you record the cassettes again.** A new recording replaces the
accepted output with the output under test. If you capture the baseline after that, the eval
compares the change to itself. The result is a pass with no value. Use this sequence:

1. Capture the baseline.
2. Change the prompt.
3. Record the cassettes again.
4. Run the judge.

Obey these design rules for all additions to this layer:

- **Pairwise, not absolute.** Absolute rubric scores change between runs by more than the effect
  that you measure. Ask "Which of these two is better?" Keep the baseline *outputs*, not the scores.
- **The judge is content; the gate is code.** `judge.py` returns a preference and a reason.
  `gate.py` owns each threshold and the pass or fail result. Do not let the model decide the result.
- **Cancel position bias.** A hash of the comparison id sets the order in which the pair is
  shown. Thus, the order is the same in each run, but about half of the set has a swapped
  order. Undo the swap before you return the result.
- **Ties are excluded, not split.** A tie shows that there is no difference. It is not half a win.
- **Make the baseline again only after a person reviews and accepts a change.** If you make it
  from the code under test, the gate compares a thing to itself. The result is a pass with no value.

The judge itself needs regular calibration against the judgement of people (§12). If nobody
examines the judge, the trust problem is only moved, not solved.

## What to test at each layer

| Layer | Pattern | Example |
|---|---|---|
| Pure helpers (validation, JSON-LD, prompt building, trimming) | Unit test in `tests/unit/` | `build_event_jsonld`, social length trim |
| Input validation (Pydantic) | Unit test. Make sure that malformed input gives a clean 400. | missing title/description |
| API contract + auth | Integration test through `TestClient` | `POST /promokit`, `401` on bad key |
| Orchestrator fan-out & partial failure | Integration test. Force one generator to fail. | EV-7 |
| Generators (social/email/landing/poster) | Integration test through the API, with a mock LLM and a mock renderer | the shape of each asset slot |
| Poster rendering | Integration test. Make sure that the PNG dimensions are correct, the PNG is not empty, and nothing overflows. | EV-5 |
| Determinism / fact grounding | Eval over the golden set, with the pinned model and a fixed temperature | EV-8 |

## Lint & types

`make lint` runs `ruff format --check` and `ruff check`. `make typecheck` runs `mypy`. Repair the
causes of warnings. Do not make them silent. Sometimes a specific `# noqa: <rule>` or
`# type: ignore[<code>]` is necessary. If so, add a comment of one line that gives the reason.
Do not disable ruff or mypy for a full module or package.
