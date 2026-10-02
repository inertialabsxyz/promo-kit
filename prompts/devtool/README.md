# Dev Console Schedule — promo-kit

Self-contained phased prompts for the **dev console**: a developer-facing tool for driving the
promo-kit API by hand, seeing what it produced, and recording human preference labels that can be
checked against the Layer 2 judge. Each phase file is a complete brief handed directly to a Claude
Code agent; **agents never read each other's prompts**.

> These prompts live in a **separate private repo** (inertialabsxyz org) and are git-ignored by the
> promo-kit repo. They are working artifacts, not part of the shipped codebase.

## Source of truth

The methodology (`.claude/templates/agent-coordination.md` §1) expects one master spec that every
phase references by section. **No document in `docs/` specifies this tool** — the console is dev
tooling, not product, and requirements/architecture deliberately describe only the shipped service.
So **this README is the master spec for this build.** Phase files reference it as
`prompts/devtool/README.md §N` and never restate its contracts.

Everything that already exists is referenced from its real home and never restated here:

- `docs/promo-kit-requirements.md` — FR-N / NFR-N / EV-N / §12 (the three evaluation layers)
- `docs/promo-kit-architecture.md` — §5 (API + wire shape), §10 (input policy), §11 (logging)
- `.claude/rules/testing.md` — the gates, the two test patterns, the Layer 2 design rules

## Gate baselines on current `main`

Re-read these here, never from a phase file — they move as phases land.

| State | `make check` | `make test-eval` |
|---|---|---|
| **Before this run (current `main`)** | **289 passed** | **186 passed, 1 skipped** |

Every phase must leave both green. There is no "broken until integration" window.

---

## 1. What the console is for

Two jobs, in this order. They are separate builds because the second sits on top of the first.

**1. Drive and inspect.** Submit an event, see all four assets rendered, regenerate one of them
with a steering hint, repeat. This exists because the service is deliberately hard to inspect by
hand:

- `observability.py` scrubs every free-text key down to a character count (architecture §10), so
  the logs *structurally cannot* show the copy. The only place a human can read what came out is
  the response body.
- `PosterAsset.imageUrl` is a `data:image/png;base64,...` URI (`generators/poster.py`). You cannot
  eyeball a PNG in a terminal.
- `POST /promokit/regenerate` takes a steering hint (FR-7). That is an interactive
  iterate-until-it-reads-right loop; driven from `curl` nobody does it more than twice.

**2. Capture human preference labels.** Show two versions of an asset side by side, record which a
human prefers, and store the label in the same shape the Layer 2 judge produces. This closes a real
gap: requirements §12 says the judge is "periodically calibrated with human spot-checks", but
`tests/quality/calibrate.py` today runs only *synthetic* controls — tie on identical text, prefer
real copy over deliberately rubric-violating filler. There is no human signal anywhere in the loop.
The labels this tool records make `make eval-agreement` (§7) possible, which is the human half.

## 2. What the console is NOT

Hard scope boundary. An agent that finds itself building any of these has gone out of scope:

- **Not an end-user interface.** No polish and no accounts. Run by a developer on their own machine
  it binds to `127.0.0.1` with no auth. The one extension is §9's **hosted mode**, added after the
  phases below shipped: the same console, deployed for a handful of trusted testers behind a login.
- **Not part of the shipped service.** It is excluded from the service's Docker image and from the
  wheel (§4); hosted mode builds a second image of its own (§9). `POST /promokit` and `POST /promokit/regenerate` gain no new behaviour, and **no file under
  `src/promokit/` is modified by any phase in this set.**
- **Not a second implementation of the pipeline.** It calls the documented HTTP API and nothing
  else (§3).
- **Not a replacement for any gate.** `make check`, `make test-eval` and `make test-quality` keep
  their existing meaning. The console adds one new *report*, `make eval-agreement`, which is a
  report a human reads — it gates no merge.

## 3. The frozen boundary rule (NFR-1)

promo-kit's decoupling requirement is that interaction is solely via the documented HTTP API. The
console is the first in-repo client, so it is the first thing that could quietly break that rule by
reaching into the orchestrator "just for debugging".

**`devtool/` may import exactly these, and nothing else from the service:**

| Import | Why it is allowed |
|---|---|
| `promokit.schemas` | The published wire contract. Validating responses against it is how the console detects contract drift. |
| `quality.judge` | `presents_swapped` — human presentation order must be cancelled the same way the judge's is, or the labels and the verdicts are not comparable. |
| `quality.rubrics` | `COPY_QUALITY` — the human must judge on the same criteria as the judge. |
| `quality.baseline` | The committed accepted outputs, one side of a comparison pair. |
| `quality.generate` | `render_social` / `render_email` — the human must read the *exact* string the judge reads. |

**Forbidden, in every phase:** `promokit.orchestrator`, `promokit.generators.*`,
`promokit.providers.*`, `promokit.browser`, `promokit.app`. Phase 1 writes a test that greps
`devtool/` for these and fails; it stays green for the rest of the run.

`quality.*` resolves only with `tests/` on the path, exactly as `make eval-baseline` already does
(`PYTHONPATH=src:tests`). Every console Make target sets it.

## 4. File ownership map

```
devtool/                        # the console package — NOT under src/, not packaged, not in the image
  __init__.py                   → Phase 1
  models.py                     → Phase 1   FROZEN (§5)
  client.py                     → Phase 1   FROZEN (§6)
  golden.py                     → Phase 1   FROZEN
  runs.py                       → Phase 1   FROZEN
  server.py                     → Phase 1   FROZEN (routes + stubs, §6)
  cli.py                        → Phase 1 STUB  → Phase 2b implements
  labels.py                     → Phase 1 STUB  → Phase 3 implements
  static/index.html|app.js|styles.css     → Phase 2a
  static/compare.html|compare.js          → Phase 3
  runs/                         → git-ignored run store (written at run time, never committed)
  labels/labels.jsonl           → COMMITTED — the human judgement record

tests/devtool/                  # console tests
  test_boundary.py, test_models.py, test_client.py,
  test_golden.py, test_runs.py, test_server.py            → Phase 1
  test_console_page.py                                    → Phase 2a
  test_cli.py                                             → Phase 2b
  test_labels.py, test_server_compare.py, test_compare_page.py → Phase 3
  test_end_to_end.py                                      → Phase 4

tests/quality/agreement.py      → Phase 3 (NEW FILE — edits no existing quality module)

Makefile, .gitignore, .dockerignore   → Phase 1 ONLY, frozen after (§8)
README.md                             → Phase 4 ONLY
src/promokit/**                       → nobody. Untouched by this entire run.
```

## 5. Frozen contracts — `devtool/models.py`

Phase 1 writes these and freezes them. Later phases import; none edit. Field names are
`snake_case` here (this is internal storage, not the wire); the *wire* payloads inside `event`,
`options` and `response` keep the service's camelCase verbatim.

```python
ASSETS: tuple[str, ...] = ("social", "poster", "landing", "email")
JUDGED_ASSETS  # re-exported from quality.baseline — ("social", "email")

@dataclass(frozen=True)
class RunRecord:
    run_id: str            # "r-0001"; monotonic within a store, assigned by runs.py
    correlation_id: str    # what the console sent as X-Request-ID (see §6)
    created_at: str        # ISO 8601, supplied by the caller — models.py never reads a clock
    event_id: str | None   # golden-set id, or None for an ad-hoc event
    event: dict[str, Any]  # the EventIn payload as sent
    options: dict[str, Any]
    asset: str | None      # single asset for a regenerate run; None for a full kit
    hint: str | None       # the tweakHint for a regenerate run
    status_code: int
    duration_seconds: float
    response: dict[str, Any]   # the raw JSON body, unmodified

@dataclass(frozen=True)
class PreferenceLabel:
    comparison_id: str     # from comparison_id_for(); stable, and it seeds presentation order
    asset: str             # one of JUDGED_ASSETS
    event_id: str
    context: str           # the identical context string the judge is given
    candidate_a: str       # verbatim text, not a pointer — see the note below
    candidate_b: str
    source_a: str          # "run:r-0007" | "baseline"
    source_b: str
    winner: Literal["a", "b", "tie"]
    reason: str            # the human's note; may be ""
    swapped: bool          # the order actually shown, == presentation_swapped(comparison_id)
    labeller: str
    labelled_at: str       # ISO 8601, supplied by the caller

def comparison_id_for(asset: str, event_id: str, candidate_a: str, candidate_b: str) -> str:
    """f"human:{asset}:{event_id}:{sha256(a + '\\0' + b)[:12]}" — stable across runs and machines."""

def presentation_swapped(comparison_id: str) -> bool:
    """Delegates to quality.judge.presents_swapped. One implementation, never a second."""
```

**Labels store both candidates verbatim, not pointers.** This is the same principle
`tests/quality/baseline.py` already applies to the baseline: what a judgement was made against has
to be a fixed, reviewable artefact. A label pointing at a run file is worthless the moment that run
is pruned, and `make eval-agreement` needs to hand the judge the exact pair the human saw.

**`comparison_id` is a hash of the candidate text.** Re-labelling the same pair produces the same
id, so a re-label supersedes cleanly; labelling different text produces a different id, so two
labels can never be silently conflated.

## 6. The dev server — `devtool/server.py`

A second FastAPI app, entirely separate from `promokit.app`. It serves the static console and a
small JSON API the page and the CLI both use.

**Configuration** (env, all optional):

| Variable | Default | Meaning |
|---|---|---|
| `PROMOKIT_CONSOLE_BASE_URL` | `http://127.0.0.1:8000` | the running promo-kit to drive |
| `PROMOKIT_API_KEY` | — | presented as `Authorization: Bearer <key>` (`src/promokit/auth.py`) |
| `PROMOKIT_CONSOLE_PORT` | `8100` | the console's own port |
| `PROMOKIT_CONSOLE_LABELLER` | `$USER` | recorded on every label |

**Correlation ids.** The service adopts an inbound `X-Request-ID` (`app.py`,
`observability.new_correlation_id`) but does **not** echo one back. So the console generates its own
— `console-<run_id>` — sends it, stores it on the `RunRecord`, and shows it in the UI. That is what
ties a run in the console to its line in the service's logs.

**Routes** — Phase 1 writes every one of these. The compare routes are stubs that return `501` with
`{"error": "not implemented: Phase 3"}` until Phase 3 implements them.

| Route | Phase | Returns |
|---|---|---|
| `GET /` | 1 (route) / 2a (page) | `static/index.html` |
| `GET /compare` | 1 (route) / 3 (page) | `static/compare.html` |
| `GET /api/golden` | 1 | the golden set: `[{id, event, options}]` |
| `GET /api/config` | 1 | `{base_url, labeller, judged_assets, platform_limits}` — no secrets, ever |
| `POST /api/run` | 1 | `{event, options, event_id?}` → a stored `RunRecord` |
| `POST /api/regenerate` | 1 | `{asset, event, options, event_id?}` → a stored `RunRecord` |
| `GET /api/runs` | 1 | run summaries, newest first |
| `GET /api/runs/{run_id}` | 1 | one full `RunRecord` |
| `GET /api/compare/pairs` | **1 stub → 3** | pairs to label for a run |
| `POST /api/labels` | **1 stub → 3** | append one `PreferenceLabel` |
| `GET /api/labels` | **1 stub → 3** | labels recorded so far |

**No secret ever crosses this API.** `GET /api/config` returns the base URL and the labeller; the
API key is read from the environment inside `client.py` and never appears in a response, a run
record, a label, or a log line (NFR-6, and the console is not exempt from it).

## 7. The payoff — `make eval-agreement`

Phase 3 adds `tests/quality/agreement.py`, a new module alongside `calibrate.py` that edits no
existing quality file. It reads `devtool/labels/labels.jsonl`, rebuilds a `quality.judge.Comparison`
from each label's stored text and id, asks the real `LLMJudge` with `quality.rubrics.COPY_QUALITY`,
and reports how often the judge agreed with the human.

Because the label carries the id, the judge sees the pair in the *same presentation order* the human
did, and both verdicts come back already mapped out of that order — so the comparison is apples to
apples.

It follows the layer's existing design rules (`.claude/rules/testing.md`):

- **The judge is content; the gate is code.** The script computes agreement and applies the
  threshold; the model decides nothing.
- **Ties are excluded, not split.** A pair where either side said "tie" is dropped from the
  agreement rate and reported separately.
- **The report is the point.** Like `calibrate.py`, its value is the disagreement list a human
  reads — every disagreement printed with both the human's note and the judge's reason.

Live and billed, but tiny: one judge call per label, no generation. Never reachable from
`make check` or `make test-eval`.

## 8. Make targets — all four added by Phase 1, frozen after

Phase 1 adds all of them up front, including the two whose modules are still stubs. This is
deliberate: the Makefile is the one file three phases would otherwise all want to edit, and a shared
file edited on parallel branches is the methodology's #1 merge conflict.

```make
console          # run the console server (foreground, 127.0.0.1)
console-run      # PYTHONPATH=src:tests ... python -m devtool.cli $(ARGS)   [Phase 2b implements]
eval-agreement   # PYTHONPATH=src:tests ... python -m quality.agreement     [Phase 3 implements]
```

Phase 1 also extends the two existing gate targets to cover the new code — `test` gains
`tests/devtool`, `typecheck` gains `devtool` — and adds `devtool/runs/` to `.gitignore` and
`devtool/` to `.dockerignore`.

## 9. Hosted mode — the console for trusted testers

Added after Phases 1–3 shipped, as a single change; it has no phase file. It exists so the people
helping refine promo-kit's output can run it, compare, and label without a checkout — and so every
deployment of the service comes with a console already pointed at it.

Local behaviour is unchanged and remains the default: with none of the variables below set, the
console is exactly what §§1–8 describe.

**Logins** (`devtool/auth.py`). Each tester has a name and an access code; a signed, `HttpOnly`,
`Secure`, `SameSite=Strict` cookie carries the name for seven days. With logins on, every route but
`/login` and `/static/*` needs a session — a page is redirected to `/login`, an API call gets `401`.
`main` refuses to bind off loopback unless logins are configured, and testers configured without a
session secret is an error, not "no auth". The access code is part of what the cookie's signature
covers, so replacing a tester's code ends the sessions opened with the old one.

**Storage** (`devtool/store.py`). A hosted container's disk is discarded when it scales to zero, so
runs and labels go to a SQL database instead of the files §5 describes. The records are the same
JSON; a label read back from the database is byte-identical to the line `labels.append` writes.

**Labels are per tester.** The label's `labeller` is the logged-in name. A tester sees, and is
marked "already labelled" by, only their own labels — testers share runs but judge blind.
`GET /api/labels/export` returns every tester's labels as `labels.jsonl` lines, to be appended to
the committed file that `make eval-agreement` (§7) reads. *Known limit:* `agreement.py` keeps the
last label per comparison regardless of labeller, so where two testers labelled the same pair it
scores only the later one.

**A daily run limit per tester** (`429` past it): every run is up to four provider completions,
and the login is the only thing in front of that spend.

| Variable | Default | Meaning |
|---|---|---|
| `PROMOKIT_CONSOLE_TESTERS` | — | `name:code,name:code`. Setting it turns logins on. Codes are at least 16 characters. |
| `PROMOKIT_CONSOLE_SESSION_SECRET` | — | signs the session cookie; required with the above, at least 32 characters |
| `PROMOKIT_CONSOLE_HOST` | `127.0.0.1` | bind address; anything else requires logins |
| `PROMOKIT_CONSOLE_DATABASE_URL` | — | `postgresql://…` or `sqlite:///path`; falls back to `DATABASE_URL`, then to the file stores |
| `PROMOKIT_CONSOLE_DAILY_RUN_LIMIT` | `50` | runs per tester per UTC day, when logins are on |

| Route | Returns |
|---|---|
| `GET /login` | `static/login.html` |
| `POST /login` | `{name, code}` → `204` and the session cookie, or `401` |
| `GET /logout` | clears the session, redirects to `/login` |
| `GET /api/labels/export` | every label, all testers, as `labels.jsonl` lines |

`GET /api/config` gains `login` (whether logins are on); its `labeller` is the logged-in tester.

**Appearance.** The console wears Efímera's design system, in its calm admin treatment: the colour
tokens, the three fonts (Fraunces, Archivo, DM Mono), the two button styles and the dark header
band are lifted from efimera-ticket, whose `planning/design-system.md` is the source of truth. The
tokens live in `devtool/static/styles.css`; nothing else may hardcode a colour, and dark mode
follows the device as it does there. Generated emails and landing pages are always shown on white.

**Deployment.** `Containerfile` builds the console image; `vercel.json` deploys it as a second
service beside the API and binds it privately to that deployment's API. Operating it is in
`docs/deployment.md`.

---

## Sequencing Overview

```
Step 1 (single agent):   Phase 1 — Foundation: contracts, client, dev server, stubs, gates
                                        │
                    ┌───────────────────┴───────────────────┐
Step 2 (parallel):    Phase 2a — Inspect UI          Phase 2b — CLI sweep
                    └───────────────────┬───────────────────┘
                                   merge both
                                        │
Step 3 (single agent):   Phase 3 — Pairwise feedback + judge agreement
                                        │
Step 4 (single agent):   Phase 4 — End-to-end, docs, scope sweep
```

**Dispatch rules:**

1. Run Phase 1; review; **merge to main** before anything else. It freezes every contract the
   later phases compile against and writes every stub they replace.
2. Launch Phases 2a and 2b concurrently on separate branches — 2a owns `devtool/static/`, 2b owns
   `devtool/cli.py`, and neither depends on the other's runtime behaviour. Merge both.
3. Run Phase 3. It is sequential after 2a because its compare page reuses 2a's asset renderers.
4. Run Phase 4 last. Its verification *is* this spec's definition of done.

## Phase summary

| Phase | File | Owns (writes) | Covers | Depends on | Parallel? |
|-------|------|---------------|--------|------------|-----------|
| 1 | `phase-1-foundation.md` | `devtool/models.py` · `client.py` · `golden.py` · `runs.py` · `server.py` · **stubs** `cli.py` + `labels.py`, `Makefile`, `.gitignore`, `.dockerignore`, `tests/devtool/test_{boundary,models,client,golden,runs,server}.py` | §3, §4, §5, §6, §8 | nothing | no |
| 2a | `phase-2a-inspect-ui.md` | `devtool/static/index.html` · `app.js` · `styles.css`, `tests/devtool/test_console_page.py` | §1 job 1 | Phase 1 | **yes** (with 2b) |
| 2b | `phase-2b-cli.md` | `devtool/cli.py`, `tests/devtool/test_cli.py` | §1 job 1, batch | Phase 1 | **yes** (with 2a) |
| 3 | `phase-3-feedback.md` | `devtool/labels.py`, `devtool/static/compare.html` + `compare.js`, compare routes in `server.py`, `tests/quality/agreement.py`, `tests/devtool/test_{labels,server_compare,compare_page}.py` | §1 job 2, §5, §7 | Phases 2a + 2b | no |
| 4 | `phase-4-integration.md` | `tests/devtool/test_end_to_end.py`, `README.md` | end-to-end, docs, §2 scope sweep | Phase 3 | no |

## Conventions shared by every phase

- **Quality gate:** `make check` must pass before **every** commit — no exceptions
  (`.claude/rules/commits.md`). Baseline on current `main`: **289 passed**.
- **Pre-PR gate:** `make test-eval` must stay green — **186 passed, 1 skipped**. No phase in this
  set touches a prompt, generator, response schema or provider adapter, so **no phase may change
  that number.** A phase that moves it has modified the service and is out of scope (§2).
- **Review gate:** each phase spawns a review agent before opening its PR
  (`.claude/rules/review-gate.md`), then opens a **draft** PR to `main` and posts the agent run
  report comment (`.claude/rules/pull-requests.md`).
- **Commits:** `type(scope): description`, imperative, ≤ 72 chars, one logical change each. Use the
  new scope **`devtool`** for console code, and the existing `evals` scope for
  `tests/quality/agreement.py`.
- **Branch naming:** `feat/devtool-<id>-<short-name>`.
- **Frozen after Phase 1** (no later phase edits these): `devtool/models.py`, `devtool/client.py`,
  `devtool/golden.py`, `devtool/runs.py`, the route table and config handling in
  `devtool/server.py`, `Makefile`, `.gitignore`, `.dockerignore`. A phase that thinks it needs to
  change one must stop and flag it rather than edit it on a branch.
- **`src/promokit/**` is untouched by every phase.** If the console appears to need a service
  change, that is a finding to report, not a change to make.
- **Test mandate:** every feature commit ships a test; every bug fix ships a regression test
  (`.claude/rules/testing.md`).
- **Stubs stay stubs until their owner implements them.** Phase 2a mocks the compare routes it does
  not own; it never implements `labels.py`.
- **Generated HTML is rendered sandboxed.** `bodyHtml` from the landing and email assets is LLM
  output. Anywhere the console displays it as HTML it goes in an `<iframe sandbox srcdoc=...>` with
  no `allow-scripts`. Never `innerHTML`.

## How to dispatch

1. Run Phase 1; review; merge to main.
2. Launch Phases 2a and 2b concurrently (separate branches, disjoint files); merge both.
3. Run Phase 3; merge.
4. Run Phase 4. The console is then done: `make check` and `make test-eval` green, `make console`
   drives the API by hand, `make console-run ARGS="--all"` sweeps the golden set, and
   `make eval-agreement` reports whether the Layer 2 judge agrees with the humans.
