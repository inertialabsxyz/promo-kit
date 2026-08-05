# Step 2b — Phase 2b: The CLI sweep

**Branch:** `feat/devtool-2b-cli`
**Depends on:** Phase 1 merged to `main`
**Runs in parallel with:** Phase 2a (inspect UI) — it owns `devtool/static/`, you own `devtool/cli.py`

**Prompt:**

You are implementing the **CLI** half of the promo-kit dev console: a scriptable front end to the
same API the console page drives, for the jobs a page is bad at — sweeping the whole golden set,
diffing two runs, and being called from a shell loop.

The master spec for this build is `prompts/devtool/README.md`. Read **§1 (what it is for)**, **§2
(what it is NOT)**, **§3 (the frozen boundary rule)** and **§8 (Make targets)** before writing any
code.

You own **`devtool/cli.py`** and **`tests/devtool/test_cli.py`**. Nothing else.

### Context (what Phase 1 delivered — you can rely on all of it)

- `devtool/cli.py` — **your stub.** It currently contains a typed
  `main(argv: list[str]) -> int` raising `NotImplementedError("not implemented: Phase 2b")`, marked
  `# Phase 2b stub — owner implements`, with a `__main__` guard. **Keep that signature**: the
  Makefile target `console-run` invokes it as `python -m devtool.cli $(ARGS)`.
- `devtool/client.py` — `ConsoleClient`, an async `httpx` client for the service. `promokit(...)`
  and `regenerate(...)` each take the payload plus a correlation id and return `(status_code, body,
  elapsed_seconds)`. It reads `PROMOKIT_CONSOLE_BASE_URL` (default `http://127.0.0.1:8000`) and
  `PROMOKIT_API_KEY` at construction and sets `Authorization: Bearer <key>` and `X-Request-ID`.
  The key never appears in a return value or a log line — keep it that way.
- `devtool/golden.py` — loads the 18 records from `tests/eval/golden/events.json`, by id and as an
  ordered list. Each is `{"id": str, "event": {...}, "options"?: {...}}`.
- `devtool/runs.py` — the run store: `next_run_id()` (monotonic `r-0001`), `save`, `load`,
  `list_summaries()`. Files live under `devtool/runs/`, which is git-ignored.
- `devtool/models.py` — `RunRecord` (frozen), and `ASSETS == ("social", "poster", "landing",
  "email")`. `RunRecord` does not read a clock: you pass `created_at` in.
- `src/promokit/schemas.py` — the wire contract. Every asset carries `status: "ok" | "error"` and a
  `message`; one asset erroring while the others succeed is the specified fail-soft behaviour
  (FR-9), not a failure of the request. `POST /promokit` always returns `200`.
- `Makefile` already has `console-run: PYTHONPATH=src:tests uv run python -m devtool.cli $(ARGS)`.
  It is **frozen** — you implement the module behind it, you do not edit the target.
- The service's per-asset timeout is 45s (`Settings.asset_timeout_seconds`) and the client's read
  timeout is 120s. A full-kit run against a live provider takes tens of seconds; an 18-event sweep
  run serially would take many minutes.

### Your Task

Implement `devtool/cli.py` with `argparse` (stdlib — add no dependency). Three subcommands:

1. **`run`** — generate a full kit.
   - `--event-id <id>` — one golden event
   - `--all` — every golden event
   - `--file <path.json>` — an ad-hoc event, either a bare `EventIn` object or a full
     `{event, options}` record
   - Exactly one of the three is required; say so clearly when none or several are given.
   - Each run stores a `RunRecord` via `devtool/runs.py` with correlation id `console-<run_id>`,
     matching what the server does — so a CLI run and a UI run are indistinguishable in the store
     and in the service's logs.

2. **`regen`** — re-roll one asset.
   - `--event-id <id>` (or `--file`), `--asset <social|poster|landing|email>`, `--hint "<text>"`
   - Stores a `RunRecord` with `asset` and `hint` populated.

3. **`show`** — read the store, no network.
   - `show --list` prints run summaries newest first; `show <run_id>` prints one full record as
     JSON.

Behaviour that matters:

4. **Bounded concurrency on `--all`.** Sweep with an `asyncio.Semaphore`, default 4, overridable
   with `--concurrency`. Use 4 as the default for the same reason `tests/quality/generate.py`
   does (`MAX_CONCURRENT_EVENTS = 4`): the point of a sweep is to finish, not to trip the
   service's rate limit (`Settings.rate_limit_per_minute` is 60 per key) and turn a sweep into a
   retry storm.

5. **Two output modes.** Default is a human summary table — one row per event: id, per-asset status,
   duration, run id — followed by a count of assets that came back `"error"`. `--json` prints the
   `RunRecord`s as a JSON array to stdout and nothing else, so the command composes with `jq`.
   Keep every human-readable line on stderr in `--json` mode; a stdout that is not valid JSON when
   `--json` was asked for is a bug.

6. **Exit codes.** `0` when every asset in every run returned `"ok"`. `1` when any asset returned
   `"error"`, when any request returned a non-2xx, or on a usage error. This is what makes the
   command usable in a shell loop or a pre-flight check. Print *why* — a bare exit code is not a
   diagnosis. A non-2xx must print the status and the response body: the service's `400` is the
   structured `{error, details}` envelope and the details are the useful part.

7. **Determinism in the output.** Sort the summary table by golden-set order, not by completion
   order, so two sweeps of the same set produce diffable output. Concurrency is an optimisation and
   must not leak into the report.

8. **`tests/devtool/test_cli.py`** — per `.claude/rules/testing.md`, unit-test the pure parts
   directly and drive the rest against a fake client; no network, no live service, no LLM.
   - argument parsing: each subcommand's valid forms; zero-or-multiple event selectors is a usage
     error with a message, not a traceback
   - `run --event-id` stores exactly one `RunRecord` with the right event and
     `correlation_id == "console-" + run_id`
   - `run --all` stores 18 records and respects `--concurrency` (assert the fake never sees more
     than N in flight — this is the assertion that would catch the semaphore being dropped)
   - the summary table is in golden-set order regardless of the order the fake completes in
   - **exit code 1 when one asset comes back `status: "error"`, and 0 when all four are `"ok"`** —
     this is the contract the whole command is for
   - `--json` emits parseable JSON on stdout with nothing else mixed in
   - a fake returning `400` prints the `details` and exits 1
   - `show --list` and `show <run_id>` read the store without touching the client at all

### Do Not Touch

- `src/promokit/**` — the service. Untouched by this entire prompt set.
- `devtool/models.py`, `client.py`, `golden.py`, `runs.py`, `server.py` — **frozen after Phase 1**.
  You consume them. If one seems to be missing something you need, stop and report it rather than
  editing a frozen file on a parallel branch.
- `devtool/static/**` — Phase 2a's domain, running concurrently with you. **Do not build a UI, and
  do not add a `--serve` or `--open` flag** — serving the console is `make console`, which exists.
- `devtool/labels.py` and anything to do with preferences, comparisons, ratings or judging —
  Phase 3's domain. The stub raises `NotImplementedError("not implemented: Phase 3")`; leave it.
  **Add no `label`, `compare` or `judge` subcommand.**
- `Makefile`, `.gitignore`, `.dockerignore`, `pyproject.toml` — frozen after Phase 1. `console-run`
  already exists and already passes `$(ARGS)`.
- `tests/quality/**`, `tests/eval/**`, `tests/unit/**`, `tests/integration/**` — not yours.
- `README.md` — Phase 4's domain.

### Verification

```bash
make check
# → all prior tests plus tests/devtool/test_cli.py pass; ruff and mypy --strict clean.

make test-eval
# → EXACTLY 186 passed, 1 skipped. Unchanged — you did not touch the service.

PYTHONPATH=src:tests uv run python -m devtool.cli --help
# → usage listing the three subcommands: run, regen, show
#   (NOT "NotImplementedError: not implemented: Phase 2b" — the stub is gone)

PYTHONPATH=src:tests uv run python -m devtool.cli run
# → usage error naming --event-id / --all / --file; exit code 1, no traceback
```

Manual smoke against a running service (a full `--all` sweep is 18 live kits and is billed — run
one event first, and only sweep if you mean to):

```bash
PROMOKIT_API_KEY=devkey uv run uvicorn promokit.app:app --port 8000 &

PROMOKIT_API_KEY=devkey make console-run ARGS="run --event-id jazz-night-full"
# → a one-row table: jazz-night-full  social:ok poster:ok landing:ok email:ok  ~30s  r-0001
echo $?
# → 0

PROMOKIT_API_KEY=devkey make console-run ARGS="regen --event-id jazz-night-full --asset social --hint 'much more playful'"
# → the regenerated social asset, stored as a new run with hint recorded

PROMOKIT_API_KEY=devkey make console-run ARGS="run --event-id jazz-night-full --json" | jq -r '.[0].correlation_id'
# → console-r-0003   (clean JSON on stdout, nothing else mixed in)

PROMOKIT_API_KEY=wrong make console-run ARGS="run --event-id jazz-night-full"
# → prints 401 and the reason; exit code 1
```

Confirm before opening the PR: `devtool/labels.py` still raises `NotImplementedError`, the three
compare routes still return `501`, and you added nothing under `devtool/static/`. Then follow
`.claude/rules/review-gate.md` and `.claude/rules/pull-requests.md`.
