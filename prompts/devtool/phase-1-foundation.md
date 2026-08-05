# Step 1 — Phase 1: Foundation, frozen contracts and stubs

**Branch:** `feat/devtool-1-foundation`
**Depends on:** nothing (first phase of this set; current `main`)
**Runs in parallel with:** nothing

**Prompt:**

You are implementing Phase 1 of the promo-kit **dev console** — a developer-facing tool for driving
the promo-kit HTTP API by hand and, later, recording human preference labels against it.

The master spec for this build is `prompts/devtool/README.md`. Read **§1 (what it is for)**, **§2
(what it is NOT)**, **§3 (the frozen boundary rule)**, **§4 (file ownership)**, **§5 (frozen
contracts)**, **§6 (the dev server)** and **§8 (Make targets)** before writing any code. Do not
restate its contracts in code comments — implement them.

This phase builds the foundation only: the frozen data contracts, the HTTP client, the golden-set
loader, the run store, the dev server with its full route table, and stubs for the two modules
later phases own. **It builds no user interface and no CLI behaviour** — those are Phases 2a and
2b, and this phase must leave their entry points as stubs.

### Context (the repo as you will find it)

promo-kit is a finished, green service. `make check` passes with **289 passed**; `make test-eval`
passes with **186 passed, 1 skipped**. Both numbers must be the same or higher when you are done,
and `make test-eval` must be *exactly* unchanged — nothing in this phase touches a prompt,
generator, response schema or provider adapter.

What you can rely on, all of it stable and none of it yours to modify:

- `src/promokit/app.py` — the service. `POST /promokit` (always `200`, per-asset errors inline),
  `POST /promokit/regenerate` (returns one asset), `GET /health`. Both POST routes require
  `Authorization: Bearer <key>` (`src/promokit/auth.py`) and honour an inbound `X-Request-ID`
  header as the correlation id — but **do not echo it back**, which is why §6 has the console
  generate and record its own.
- `src/promokit/schemas.py` — the frozen wire contract. `EventIn`, `Options`, `RegenerateOptions`
  (carries `tweakHint`), `PromoKitResponse`, `Assets`, and the four asset models each carrying
  `status: "ok" | "error"` and a `message`. `SUPPORTED_PLATFORMS == ("instagram", "x")`.
  `PosterAsset.imageUrl` is a `data:image/png;base64,...` URI.
- `tests/eval/golden/events.json` — a JSON **list** of 18 records, each
  `{"id": str, "event": {...}, "options"?: {...}}`. The ids include `jazz-night-full`,
  `evening-lecture`, `family-matinee`, `charity-gala`, `short-punchy`, `all-day-market`.
- `tests/quality/` — the Layer 2 harness. `baseline.py` (`JUDGED_ASSETS == ("social", "email")`,
  `load`, `available`, `BaselineEntry`), `judge.py` (`Comparison`, `Verdict`, `presents_swapped`),
  `rubrics.py` (`COPY_QUALITY`, `STEERING`), `generate.py` (`render_social`, `render_email`),
  `gate.py`, `calibrate.py`. All 18 golden events have a committed baseline under
  `tests/quality/baseline/`. `quality.*` imports resolve only with `tests/` on the path — pytest
  already does this via `pythonpath = ["src", "tests"]` in `pyproject.toml`, and `make eval-baseline`
  does it via `PYTHONPATH=src:tests`.
- Dependencies already present: `fastapi`, `uvicorn[standard]`, `pydantic`, `httpx`, `playwright`,
  `pytest`, `pytest-asyncio`, `ruff`, `mypy` (strict). **Add no new dependency.**

### Your Task

**Part A — the package skeleton**

1. Create `devtool/` at the repo root — *not* under `src/`. `pyproject.toml` has
   `[tool.setuptools.packages.find] where = ["src"]`, so a root-level package is automatically
   excluded from the wheel, which is what §2 requires. Add `devtool/__init__.py`.

2. Create `devtool/models.py` with **exactly** the contracts in README §5: `ASSETS`, a re-export of
   `JUDGED_ASSETS` from `quality.baseline`, the frozen dataclasses `RunRecord` and
   `PreferenceLabel`, `comparison_id_for(...)` and `presentation_swapped(...)`. Add `to_json` /
   `from_json` (or `asdict` / `model_validate`-style) helpers so both dataclasses round-trip
   through JSON losslessly. Two rules the spec is explicit about, and which you must honour:
   - `presentation_swapped` **delegates to `quality.judge.presents_swapped`**. Do not reimplement
     the hash. There is one implementation of presentation order in this repo and it is not yours.
   - Neither dataclass reads a clock. `created_at` and `labelled_at` are supplied by the caller.
     This is the determinism principle (requirements §12) applied to stored artefacts.

3. Create `devtool/client.py` — the HTTP client, per README §6. An async `ConsoleClient` wrapping
   `httpx.AsyncClient` with `promokit(...)` and `regenerate(...)` methods, each taking the payload
   and a correlation id and returning the status code, the parsed JSON body and the elapsed
   seconds. It sets `Authorization: Bearer <key>` and the `X-Request-ID` header. Read the base URL
   and key from the environment (`PROMOKIT_CONSOLE_BASE_URL`, `PROMOKIT_API_KEY`) at construction,
   never per call. The default read timeout must exceed the service's own asset timeout
   (`Settings.asset_timeout_seconds` is 45.0) — use 120s, so a slow poster render surfaces as a
   slow response rather than as a client timeout that looks like a service bug.
   - Validate successful `POST /promokit` bodies with `promokit.schemas.PromoKitResponse` and log
     (do not raise) a clear message on a mismatch. Contract drift is a thing this tool exists to
     *show*, so it must not crash on it.
   - A non-2xx response is returned to the caller as-is, with its body. The console must be able to
     display a `400` validation envelope and a `401`; swallowing them defeats the purpose.
   - **The API key never leaves this module.** It appears in no return value, no log line, and no
     stored record (NFR-6).

4. Create `devtool/golden.py` — loads `tests/eval/golden/events.json` and exposes the records by id
   and as an ordered list. Resolve the path relative to the repo root, not the working directory.

5. Create `devtool/runs.py` — an on-disk run store under `devtool/runs/`. `next_run_id()` returning
   a monotonic `r-0001`-style id, `save(record)`, `load(run_id)`, `list_summaries()` newest first.
   One JSON file per run. The store is git-ignored (Part D) and must tolerate an empty or missing
   directory.

**Part B — the dev server**

6. Create `devtool/server.py`: a FastAPI app built by `create_console_app()`, entirely separate from
   `promokit.app`. Implement **every** route in the README §6 table. The four listed as Phase 1 work
   are fully implemented; the three compare routes are stubs (Part C).
   - `GET /` and `GET /compare` serve `devtool/static/index.html` and `devtool/static/compare.html`.
     Those files do not exist yet (Phases 2a and 3). Return a `503` with a plain message naming the
     phase that owns the missing file rather than a stack trace — an agent or a human hitting the
     route early should be told what is missing, not shown a traceback.
   - Mount `devtool/static/` as static files so Phase 2a and Phase 3 need only drop files in.
   - `GET /api/config` returns `{base_url, labeller, judged_assets, platform_limits}` where
     `platform_limits` is `{"instagram": {"chars": 2200, "hashtags": 30}, "x": {"chars": 280}}` —
     the EV-2 limits from requirements §12, so the UI can show a caption length against its limit
     without hardcoding it. **It returns no key and no secret, ever.**
   - `POST /api/run` and `POST /api/regenerate` each: allocate a run id, derive the correlation id
     as `console-<run_id>`, call the client, build a `RunRecord`, save it, return it.
   - Provide the `ConsoleClient` through a FastAPI dependency so tests can override it. This is the
     seam Phases 2a, 2b, 3 and 4 all test against — get it right.
   - Add a `main()` entry point that runs uvicorn bound to `127.0.0.1` on `PROMOKIT_CONSOLE_PORT`
     (default `8100`). Bind to loopback explicitly; this tool has no auth and must not be reachable
     off the machine.

**Part C — stubs for later phases** (this is what lets Phases 2a/2b/3 compile against work that
does not exist yet — see `.claude/templates/agent-coordination.md` §D)

7. Create `devtool/cli.py` containing only a typed `main(argv: list[str]) -> int` that raises
   `NotImplementedError("not implemented: Phase 2b")`, with a `# Phase 2b stub — owner implements`
   comment and a `if __name__ == "__main__":` guard. Keep the signature stable: `make console-run`
   invokes it as `python -m devtool.cli`.

8. Create `devtool/labels.py` containing typed signatures for `append(label: PreferenceLabel) -> None`,
   `load_all() -> list[PreferenceLabel]` and `latest_by_comparison() -> dict[str, PreferenceLabel]`,
   each raising `NotImplementedError("not implemented: Phase 3")`, marked
   `# Phase 3 stub — owner implements`.

9. In `server.py`, the three compare routes (`GET /api/compare/pairs`, `POST /api/labels`,
   `GET /api/labels`) return HTTP `501` with body `{"error": "not implemented: Phase 3"}`. A `501`
   is the route-level equivalent of a stub: Phase 2a can see the route exists and is not its job,
   and Phase 3 replaces the body without touching the route table.

**Part D — gates, ignores and the boundary test**

10. `Makefile` — add all four targets from README §8 now, including the two whose modules are still
    stubs. You own this file for the whole run; no later phase edits it.
    - `console` — `PYTHONPATH=src:tests uv run python -m devtool.server`
    - `console-run` — `PYTHONPATH=src:tests uv run python -m devtool.cli $(ARGS)`
    - `eval-agreement` — `PYTHONPATH=src:tests uv run python -m quality.agreement $(ARGS)`
    - extend `test:` to `pytest tests/unit tests/integration tests/devtool`
    - extend `typecheck:` to `mypy src/promokit tests/quality devtool`
    Add each to `.PHONY`. Comment `console-run` and `eval-agreement` as "implemented in Phase 2b /
    Phase 3" so nobody reports the `NotImplementedError` as a bug. Comment `eval-agreement` as
    **live and billed**, in the same spirit as the existing `test-quality` and `eval-calibrate`
    comments.

11. `.gitignore` — add `devtool/runs/`. Runs hold generated copy and grow without bound; they are
    working state. **Do not ignore `devtool/labels/`** — the labels are the human judgement record
    and are committed, exactly as the Layer 2 baseline is.

12. `.dockerignore` — add `devtool/`. The console must not enter the shipped image (README §2).

13. `tests/devtool/test_boundary.py` — the enforceable form of README §3. Walk every `.py` file
    under `devtool/` and assert none imports `promokit.orchestrator`, `promokit.generators`,
    `promokit.providers`, `promokit.browser` or `promokit.app`. Assert the only `promokit.*` import
    anywhere in the package is `promokit.schemas`. This test is the reason NFR-1 stays true once
    the repo contains its own client; write it so its failure message names the offending file and
    import.

**Part E — the rest of the tests** (`tests/devtool/`, per `.claude/rules/testing.md`)

14. `test_models.py` — round-trip both dataclasses through JSON; `comparison_id_for` is stable
    across calls, differs when either candidate differs, and is independent of dict ordering;
    `presentation_swapped` agrees with `quality.judge.presents_swapped` on a sample of ids (this is
    the test that catches a future reimplementation).
15. `test_client.py` — drive `ConsoleClient` against a stubbed transport (`httpx.MockTransport`).
    Assert the `Authorization` and `X-Request-ID` headers are sent, that a `400` body is returned
    rather than raised, and — the regression-shaped one — that **no return value or log record
    contains the API key**.
16. `test_golden.py` — all 18 ids load; a known id (`jazz-night-full`) has the expected title.
17. `test_runs.py` — ids are monotonic and zero-padded; save/load round-trips; an empty store lists
    nothing rather than raising.
18. `test_server.py` — with the client dependency overridden by a fake: `GET /api/golden` returns 18
    records; `GET /api/config` returns the platform limits **and contains no secret**; `POST /api/run`
    stores a record whose `correlation_id` is `console-<run_id>` and returns it; `POST /api/regenerate`
    records `asset` and `hint`; the three compare routes return `501` with the Phase 3 message;
    `GET /` returns the 503-with-a-name while `index.html` is absent.

### Do Not Touch

- `src/promokit/**` — **the service. Untouched by this entire prompt set.** If the console appears
  to need a service change, stop and report it; do not make it.
- `tests/unit/**`, `tests/integration/**`, `tests/eval/**` — existing suites; read only.
- `tests/quality/**` — the Layer 2 harness; **import from it, never edit it**. `agreement.py` is a
  new file and belongs to Phase 3.
- `devtool/static/**` — Phase 2a's domain (index) and Phase 3's (compare). Create the directory and
  mount it; put no page in it.
- `devtool/cli.py` beyond the stub — Phase 2b's domain.
- `devtool/labels.py` beyond the stub, and the three compare route bodies — Phase 3's domain.
- `README.md` — Phase 4's domain.
- `pyproject.toml` — no new dependency is needed and none may be added.

### Verification

```bash
make check
# → 289 passed + your new tests/devtool tests, 0 failed. Lint and mypy --strict clean.

make test-eval
# → EXACTLY 186 passed, 1 skipped. A different number means you changed the service — revert it.

PYTHONPATH=src:tests uv run python -c "
from devtool.models import comparison_id_for, presentation_swapped
from quality.judge import presents_swapped
cid = comparison_id_for('social', 'jazz-night-full', 'aaa', 'bbb')
print(cid)
assert cid == comparison_id_for('social', 'jazz-night-full', 'aaa', 'bbb')
assert cid != comparison_id_for('social', 'jazz-night-full', 'bbb', 'aaa')
assert presentation_swapped(cid) == presents_swapped(cid)
print('contracts ok')"
# → human:social:jazz-night-full:<12 hex chars>
# → contracts ok

PYTHONPATH=src:tests uv run python -m devtool.cli
# → NotImplementedError: not implemented: Phase 2b   (the stub is intact)

uv run pytest tests/devtool/test_boundary.py -q
# → passed: devtool/ imports nothing from promokit but schemas

git check-ignore devtool/runs && ! git check-ignore devtool/labels && echo "ignores correct"
# → ignores correct
grep -q '^devtool/$' .dockerignore && echo "excluded from image"
# → excluded from image
```

Manual smoke (needs a running service and a real key — do this once, it is the whole point of the
phase):

```bash
PROMOKIT_API_KEY=devkey uv run uvicorn promokit.app:app --port 8000 &
PROMOKIT_API_KEY=devkey make console &
curl -s localhost:8100/api/config
# → {"base_url":"http://127.0.0.1:8000","labeller":"...","judged_assets":["social","email"],
#    "platform_limits":{"instagram":{"chars":2200,"hashtags":30},"x":{"chars":280}}}
#   and NO key anywhere in that output
curl -s -X POST localhost:8100/api/run -H 'content-type: application/json' \
  -d "$(PYTHONPATH=src uv run python -c "
import json;g=json.load(open('tests/eval/golden/events.json'))[0]
print(json.dumps({'event_id':g['id'],'event':g['event'],'options':g.get('options',{})}))")" \
  | python3 -c "import json,sys;r=json.load(sys.stdin);print(r['run_id'],r['correlation_id'],
    {k:v['status'] for k,v in r['response']['assets'].items()})"
# → r-0001 console-r-0001 {'social': 'ok', 'poster': 'ok', 'landing': 'ok', 'email': 'ok'}
```

Confirm before opening the PR: `devtool/cli.py` and `devtool/labels.py` still raise
`NotImplementedError`, the three compare routes still return `501`, and `devtool/static/` is empty.
Then follow `.claude/rules/review-gate.md` (spawn the review agent) and
`.claude/rules/pull-requests.md` (draft PR to `main` + the agent run report comment).
