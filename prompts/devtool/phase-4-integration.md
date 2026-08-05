# Step 4 — Phase 4: End-to-end verification, docs and scope sweep

**Branch:** `feat/devtool-4-integration`
**Depends on:** Phase 3 merged to `main` (and therefore Phases 1, 2a, 2b)
**Runs in parallel with:** nothing

**Prompt:**

You are running the final phase of the promo-kit **dev console** build. Nothing new is designed
here. Your job is to prove the pieces work together, validate the contracts the parallel phases
mocked, document the tool, and sweep the whole thing against its out-of-scope list.

The master spec for this build is `prompts/devtool/README.md`. Read **all of it** — §2 (what the
console is NOT) and §3 (the frozen boundary rule) are the checklist for your scope sweep, and §7 is
the claim the tool makes that you must confirm it delivers.

### Context (what the prior phases delivered)

- **Phase 1 — foundation.** `devtool/` at the repo root (excluded from the wheel by
  `[tool.setuptools.packages.find] where = ["src"]` and from the image by `.dockerignore`).
  `models.py` (frozen `RunRecord` and `PreferenceLabel`, `comparison_id_for`,
  `presentation_swapped` delegating to `quality.judge.presents_swapped`), `client.py` (async
  `httpx` client, `Authorization: Bearer`, `X-Request-ID`, key never leaves the module),
  `golden.py`, `runs.py` (run store under the git-ignored `devtool/runs/`), `server.py` (the full
  route table). `Makefile` targets `console`, `console-run`, `eval-agreement`; `test` covers
  `tests/devtool`, `typecheck` covers `devtool`. `tests/devtool/test_boundary.py` enforces that
  `devtool/` imports nothing from `promokit` but `schemas`.
- **Phase 2a — inspect UI.** `devtool/static/index.html`, `app.js`, `styles.css`: preset picker,
  event form, four asset panes with per-variant character counts against the EV-2 platform limits,
  the poster as an `<img>` with its pixel dimensions, per-asset regenerate with a steering hint,
  run history. Generated `bodyHtml` only inside `<iframe sandbox>` without `allow-scripts`; no
  `innerHTML`. Playwright test at `tests/devtool/test_console_page.py`.
- **Phase 2b — CLI.** `devtool/cli.py` with `run` (`--event-id` / `--all` / `--file`), `regen` and
  `show`; bounded concurrency, `--json`, exit `1` when any asset returns `status: "error"`.
- **Phase 3 — feedback.** `devtool/labels.py` (append-only JSONL at the **committed**
  `devtool/labels/labels.jsonl`, `latest_by_comparison`), the three compare routes, the compare
  page rendering both candidates in server-decided presentation order with the `COPY_QUALITY`
  rubric shown, and `tests/quality/agreement.py` behind `make eval-agreement`.

Gate state you must preserve, from `prompts/devtool/README.md`: `make test-eval` is **186 passed,
1 skipped** and must be exactly that. `make check` grows with each phase; it must be green.

### Your Task

**Part A — the end-to-end test (`tests/devtool/test_end_to_end.py`)**

1. Write the test that no single phase could: **the console driving the real service**, offline.
   Point `ConsoleClient` at the real `promokit.app` in-process via
   `httpx.ASGITransport`, with the provider dependency overridden by the cassette provider the
   Layer 1 suite already uses (`tests/conftest.py` — `CASSETTE_ROOT`, `KitCassetteProvider`; see
   how `tests/quality/make_baseline.py` builds `replay_provider`). No network, no live LLM, no
   billed call.
   - This is the one place `devtool` may reach the service by anything other than a real socket,
     and only because `ASGITransport` still speaks the documented HTTP surface — same routes, same
     headers, same status codes. Say so in the module docstring so a later reader does not take it
     as licence to import the orchestrator (README §3).
2. Assert the full loop:
   - `POST /api/run` for a golden event returns a `RunRecord` with all four assets `"ok"` and a
     `correlation_id` of `console-<run_id>`, and the record is readable back from the store;
   - `POST /api/regenerate` with an `asset` and a `tweakHint` returns a single-asset response and
     records the hint;
   - `GET /api/compare/pairs` for that run builds pairs against the committed baseline for
     `social` and `email` only;
   - `POST /api/labels` stores a label whose `winner` is correctly mapped out of presentation
     order, and `latest_by_comparison()` returns it;
   - **the label round-trips into a `quality.judge.Comparison`** with the same id, context and
     candidates — i.e. `agreement.py` could judge it. Assert this with a scripted fake judge, never
     a live one; the live path is `make eval-agreement`, run by hand.
3. Assert the auth and error paths end-to-end, since they are what a developer hits first: a wrong
   key yields a `401` surfaced as a `RunRecord` with that status, and a malformed event (e.g. a
   title over `Settings.max_title_chars`) yields the structured `400` `{error, details}` envelope
   rather than a `500` — the console must display FR-10/EV-6 behaviour, not hide it.

**Part B — validate the soft contracts the parallel phases mocked**

4. Phases 2a and 2b each mocked `ConsoleClient` and never saw the other's work. Confirm at the
   integration level that both really reach the routes they assume:
   - every `/api/*` path referenced in `devtool/static/*.js` exists on `create_console_app()`'s
     route table (a test that walks the JS for fetch paths and diffs against the app's routes —
     cheap, and it catches the typo class of bug that mocks are blind to);
   - `python -m devtool.cli run --event-id <id>` and `POST /api/run` produce **structurally
     identical** `RunRecord`s for the same event, differing only in `run_id`, `correlation_id`,
     `created_at` and `duration_seconds`. Two front ends that record runs differently would make
     the run store useless for comparison, which is the store's whole job.

**Part C — the scope sweep (README §2 and §3, made enforceable)**

5. Confirm and, where it is not already a test, make it one:
   - `git diff --stat main~N..HEAD -- src/promokit/` is **empty** across the whole build — no phase
     modified the service;
   - `make test-eval` is exactly 186 passed / 1 skipped;
   - `devtool/` imports nothing from `promokit` but `schemas` (`test_boundary.py` — confirm it is
     still green and still asserts the full forbidden list);
   - `devtool/` is absent from a built image: `make docker-build` then assert the path does not
     exist inside it;
   - `devtool/` is absent from a built wheel: build the package and assert no `devtool` entry;
   - `devtool/runs/` is git-ignored and `devtool/labels/labels.jsonl` is **not**;
   - `make check` and `make test-eval` cannot reach `tests/quality/agreement.py` — the same
     guarantee the rest of Layer 2 has, and the reason the billed layer stays deliberate.
6. Report anything the build acquired that README §2 excludes — an accidental dependency, a route
   that authenticates, a code path that would run in production. Fix it if it is a slip; flag it if
   it is a real design question.

**Part D — documentation (`README.md`)**

7. Add one concise section, **"Developer console"**, to the repo `README.md`, placed near the
   existing Make-target documentation. Cover only:
   - what it is and, in a sentence, why it exists — the logs scrub the copy (architecture §10) and
     the poster is a data-URI PNG, so the response body is the only place a human can read what the
     service produced;
   - the two commands to run it (`uvicorn promokit.app:app` in one shell, `make console` in
     another) and the env vars from README §6;
   - `make console-run ARGS="..."` for the CLI, with the `--all` sweep and the exit-code contract;
   - the labelling loop and `make eval-agreement`, marked **live and billed**, with the one-line
     statement of what it answers: does the Layer 2 judge agree with the humans (requirements §12's
     "periodically calibrated with human spot-checks");
   - that the console ships in no image, gates no merge, and is not an end-user interface.
   Match the existing README's register. Do not restate the console's internals — the phase files
   and the code are where that lives.

### Do Not Touch

- `src/promokit/**` — the service. Untouched by this entire prompt set, including by you. If your
  end-to-end test fails because of a service defect, **report it as a finding**; a service fix is a
  separate branch with its own regression test, not part of this phase.
- `tests/quality/**` except reading — including `agreement.py`, which is Phase 3's. If it has a
  defect, report it.
- `tests/quality/baseline/*.json` — do not regenerate.
- `devtool/models.py`, `client.py`, `golden.py`, `runs.py`, `server.py`, `cli.py`, `labels.py`,
  `static/**` — every phase's implementation is merged and accepted. You add tests and docs. A
  change to one of these files is a bug fix with a regression test, committed as `fix(devtool): …`,
  not a refactor.
- `Makefile`, `.gitignore`, `.dockerignore`, `pyproject.toml` — frozen since Phase 1.
- `docs/**` — the requirements and architecture describe the shipped service. The console is dev
  tooling and does not belong in them.

### Verification

This phase's verification **is** the definition of done for the whole set.

```bash
make check
# → green, including tests/devtool/test_end_to_end.py

make test-eval
# → EXACTLY 186 passed, 1 skipped

git diff --stat origin/main...HEAD -- src/promokit/
# → empty: the service was not modified by this build

uv run pytest tests/devtool -q
# → every console test green, offline, no live provider call

uv run pytest tests/devtool/test_boundary.py -q
# → devtool/ imports nothing from promokit but schemas

make docker-build && docker run --rm --entrypoint sh promo-kit:local -c 'ls /app/devtool 2>&1'
# → "No such file or directory": the console is not in the shipped image

uv build --wheel && unzip -l dist/*.whl | grep -c devtool
# → 0   (`uv build` needs no extra dependency; setuptools finds packages only under src/)

git check-ignore devtool/runs && ! git check-ignore devtool/labels/labels.jsonl && echo ok
# → ok
```

Full manual loop, once, against a live service — this is the tool doing the job it was built for:

```bash
PROMOKIT_API_KEY=devkey uv run uvicorn promokit.app:app --port 8000 &
PROMOKIT_API_KEY=devkey make console
```
1. open `http://127.0.0.1:8100`, pick `jazz-night-full`, submit → four panes, caption counts, the
   poster rendered, the correlation id shown;
2. regenerate the social pane with "much more playful" → only that pane changes;
3. follow the run header's link to `/compare?run_id=r-0001` → label social and email against the
   baseline, with a note on each;
4. `make eval-agreement` → an agreement rate and, for every disagreement, both the human's note and
   the judge's reason.

Then follow `.claude/rules/review-gate.md` (spawn the review agent against
`prompts/devtool/README.md` §2 and §7) and `.claude/rules/pull-requests.md` (draft PR to `main` +
the agent run report comment).
