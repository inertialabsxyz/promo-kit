# Step 3 — Phase 3: Pairwise feedback capture and judge agreement

**Branch:** `feat/devtool-3-feedback`
**Depends on:** Phases 2a and 2b merged to `main`
**Runs in parallel with:** nothing

**Prompt:**

You are implementing the **feedback half** of the promo-kit dev console: a side-by-side comparison
view that records which of two versions of an asset a human prefers, and a report that checks those
human labels against the Layer 2 LLM judge.

The master spec for this build is `prompts/devtool/README.md`. Read **§1 (job 2 — and *why* it
exists)**, **§2 (what it is NOT)**, **§3 (the frozen boundary rule)**, **§5 (the frozen
`PreferenceLabel` contract)**, **§6 (the routes you are filling in)** and **§7 (the payoff)** before
writing any code. Then read `.claude/rules/testing.md`, section "**Layer 2 quality evals**" — its
design rules are binding on everything you write here.

**The gap you are closing.** Requirements §12 says the judge is "periodically calibrated with human
spot-checks", but `tests/quality/calibrate.py` runs only *synthetic* controls: tie on identical
text, prefer real copy over deliberately rubric-violating filler. There is no human signal anywhere
in the loop. That means the Layer 2 gate is currently an unchecked opinion about an unchecked judge.
This phase produces the human labels and the report that compares them.

### Context (what prior phases delivered — you can rely on all of it)

**Phase 1 — frozen, yours to consume and to fill in only where stated:**

- `devtool/models.py` — `PreferenceLabel` (frozen; every field specified in README §5),
  `comparison_id_for(asset, event_id, candidate_a, candidate_b)` returning
  `human:<asset>:<event_id>:<12 hex>`, and `presentation_swapped(comparison_id)` which **delegates
  to `quality.judge.presents_swapped`**. `JUDGED_ASSETS` is re-exported from `quality.baseline` and
  is `("social", "email")`.
- `devtool/labels.py` — **your stub.** Typed signatures for `append`, `load_all` and
  `latest_by_comparison`, each raising `NotImplementedError("not implemented: Phase 3")`.
- `devtool/runs.py` — the run store: `load(run_id)`, `list_summaries()`, records under
  `devtool/runs/` (git-ignored). `devtool/labels/` is **not** ignored — labels are committed.
- `devtool/server.py` — the console app. Its route table is **frozen**; three routes are `501`
  stubs and filling in **their bodies only** is your job:
  `GET /api/compare/pairs`, `POST /api/labels`, `GET /api/labels`. `GET /compare` already serves
  `devtool/static/compare.html` (today a 503 naming Phase 3 — that is you). `GET /api/config`
  returns `{base_url, labeller, judged_assets, platform_limits}`.
- `devtool/client.py`, `devtool/golden.py` — frozen.

**Phase 2a — the inspect UI:** `devtool/static/index.html`, `app.js`, `styles.css`. It renders the
four asset panes, sandboxes generated `bodyHtml` in `<iframe sandbox>` with no `allow-scripts`, and
never uses `innerHTML`. **Reuse its asset renderers and its stylesheet** — the compare view is the
same asset shown twice, and a second renderer that drifts from the first would mean the human is
comparing rendering differences.

**Phase 2b — the CLI:** `devtool/cli.py` with `run`, `regen` and `show`. Not yours to extend.

**The Layer 2 harness in `tests/quality/` — import from it, never edit it:**

- `baseline.py` — `JUDGED_ASSETS == ("social", "email")`, `available()` (all 18 golden events have
  a committed baseline), `load(event_id) -> BaselineEntry` with `.assets: dict[str, str]` holding
  the accepted **rendered text**, plus `.model` and `.prompt_fingerprint` provenance.
- `generate.py` — `render_social(asset)` and `render_email(asset)`, the exact flattening the judge
  reads. `render_social` groups all variants for a platform under one heading because the rubric
  asks whether the three cadences read as a progression.
- `judge.py` — `Comparison(id, context, candidate_a, candidate_b)`, `Verdict(comparison_id, winner,
  reason, swapped)` with `winner: "a" | "b" | "tie"`, `presents_swapped(comparison_id)`,
  `LLMJudge`, and `parse_verdict`, which maps the judge's positional answer back to `a`/`b` before
  returning. `JUDGE_TEMPERATURE = 0.0`.
- `rubrics.py` — `COPY_QUALITY` and `STEERING`.
- `calibrate.py` — the shape to imitate for `agreement.py`: a `python -m` module, a printed report
  as the real output, a boolean exit code, live and billed but tiny.
- `Makefile` already has `eval-agreement: PYTHONPATH=src:tests uv run python -m quality.agreement
  $(ARGS)`. **Frozen** — implement the module behind it.

### Your Task

**Part A — the label store (`devtool/labels.py`)**

1. Implement the three stubbed functions over an append-only JSONL file at
   `devtool/labels/labels.jsonl`. Append-only, because a re-label should be visible as a change of
   mind rather than silently overwrite the record of what someone first thought.
2. `latest_by_comparison()` returns the **last** label per `comparison_id`, so a re-label
   supersedes. Every reader (the API, the report) uses this, never the raw list.
3. Tolerate a missing file and skip a malformed line with a warning rather than crashing — this
   file is hand-editable and lives in git, so a bad merge must not take the tool down.
4. Write labels with `ensure_ascii=False` and a trailing newline per record, one JSON object per
   line, keys in a stable order. This file is committed and diffed by humans; a diff that reorders
   keys on every write is useless.

**Part B — pair construction (in `devtool/labels.py` or a helper it owns)**

5. Build the pairs a human can label. Two sources, both required:
   - **run vs baseline** — a console run's asset against `quality.baseline.load(event_id).assets[asset]`.
     This is the human analogue of EV-10, and it is the pair that makes `make eval-agreement`
     meaningful, because the baseline side is exactly what the judge compares against.
   - **run vs run** — two console runs of the same golden event. This covers the steering case: a
     plain run against a `regen --hint ...` run is the human analogue of EV-11.
6. **Render both sides with `quality.generate.render_social` / `render_email`.** Reconstruct the
   asset object from the stored `RunRecord.response` using `promokit.schemas.SocialAsset` /
   `EmailAsset` and pass it to the harness renderer. Do not write your own flattening. The human
   must read the byte-identical string the judge would; if the two differ, an agreement number
   between them means nothing.
7. Only `JUDGED_ASSETS` are pairable. The poster is a template render whose gate is EV-5's pixel
   assertions, and landing is deterministic string assembly unless the opt-in polish is enabled —
   neither has copy for a rubric to have an opinion about. `baseline.py` says exactly this; do not
   widen it.
8. Skip pairs whose two sides are **byte-identical**. `tests/quality/test_ev10_copy_quality.py`
   drops these for the judge and the same reasoning applies harder to a human: asking someone to
   choose between a string and itself teaches nothing and costs attention.
9. The `context` string on a pair must be built the same way EV-10 builds it — the event's title and
   description, then "These are both `<asset>` copy for that event." — because `agreement.py` hands
   that same context to the judge.

**Part C — the compare routes (bodies only; the route table is frozen)**

10. `GET /api/compare/pairs?run_id=<id>[&other=<run_id>]` → the pairs for that run: `other` given
    means run-vs-run, absent means run-vs-baseline. Each pair returns `comparison_id`, `asset`,
    `event_id`, `context`, `source_a`, `source_b`, a flag for whether it is already labelled, and
    **`first` / `second`, the two candidates already in presentation order** per
    `presentation_swapped(comparison_id)`.
    - **The response must not reveal which side is `a`.** Not in a field name, not in the ordering,
      not in a stray `is_a` boolean. Position bias is why the swap exists; a UI that can tell which
      side is the new output can leak that to the human, and then the label measures loyalty rather
      than preference.
11. `POST /api/labels` ← `{comparison_id, winner_position: "first" | "second" | "tie", reason}`.
    The **client answers in positions; the server maps position to `a`/`b`** using
    `presentation_swapped(comparison_id)`, exactly as `quality.judge.parse_verdict` does for the
    judge. Undoing the swap in one place server-side means no caller can forget it. Fill in
    `labeller` from `PROMOKIT_CONSOLE_LABELLER` (default `$USER`), `labelled_at` from the server
    clock, and both candidates' verbatim text; store via `labels.append`.
12. `GET /api/labels` → `latest_by_comparison()`, newest first, with a count.

**Part D — the compare page (`devtool/static/compare.html`, `compare.js`)**

13. A two-column view: the pair's two candidates rendered **with Phase 2a's asset renderers and
    stylesheet**, in the server-supplied order, under neutral headings ("Left" / "Right" — never
    "new" / "baseline", never "A" / "B").
14. **Show the rubric.** Display `quality.rubrics.COPY_QUALITY` on the page, served through an
    endpoint or embedded at render time. The human must judge on the same criteria as the judge;
    an agreement rate between a human answering "which do I like" and a judge answering the rubric
    is a comparison of two different questions.
15. Three buttons — **Left better / Right better / Tie** — and a free-text note box posted as
    `reason`. Make the note easy to skip and obvious to fill: the disagreement list in the report is
    only useful when the human said why.
16. **Ties are recorded, not avoided.** They are excluded from the agreement rate, not split
    (`.claude/rules/testing.md`) — but a human forced to pick when they genuinely cannot tell
    injects noise into the very number the report exists to produce.
17. Show progress ("3 of 11 pairs labelled"), skip to the next unlabelled pair after each answer,
    and allow re-labelling a pair already answered. Add a link from the inspect page's run header to
    `/compare?run_id=<id>` — this is the only change you make to a Phase 2a file, and it is one
    anchor tag.
18. The same rendering rules apply here: generated `bodyHtml` only inside `<iframe sandbox>` with no
    `allow-scripts`; no `innerHTML` anywhere.

**Part E — the payoff (`tests/quality/agreement.py`, a NEW file)**

19. Write `tests/quality/agreement.py` as a `python -m quality.agreement` module in the shape of
    `calibrate.py`. It reads `devtool/labels/labels.jsonl` via `latest_by_comparison()`, rebuilds a
    `quality.judge.Comparison` from each label's stored `comparison_id`, `context`, `candidate_a`
    and `candidate_b`, and asks the real `LLMJudge` with `rubrics.COPY_QUALITY`.
    - Because the label carries the id, the judge sees the pair in the **same presentation order**
      the human did, and both verdicts arrive already mapped out of that order. That is what makes
      the comparison apples to apples; say so in the module docstring.
20. Report, in the terms a human needs to act on it:
    - agreement rate over pairs where **both** sides expressed a preference;
    - counts of human-tie-judge-decided and human-decided-judge-tie, listed separately — ties are
      excluded, never split;
    - **every disagreement printed in full**: the event, the asset, the human's winner and note,
      the judge's winner and reason. This list is the actual product. An agreement rate on its own
      tells you there is a problem; the list tells you whether the judge or the rubric is wrong.
21. **The judge is content; the gate is code.** Compute the rate and apply the threshold in
    deterministic code in this module; the model decides nothing. Use a named module-level constant
    with a comment justifying the number, in the style of `gate.py`'s `TOLERANCE_SIGMA` and
    `MIN_STEER_WIN_RATE`. Exit `0`/`1` on it — but the printed report is the point, as it is in
    `calibrate.py`.
22. Handle the empty case honestly: no labels means "nothing to check", printed as such, and it must
    **not** report a confident pass. An unchecked judge is precisely the state this file exists to
    make visible — `test_ev10_copy_quality.py` skips rather than passes vacuously for the same
    reason.
23. Bound concurrency with a semaphore as `test_ev10_copy_quality.py` does, and support
    `--limit N` so a first run can be cheap. State in the docstring and the Makefile-adjacent
    comment that this is **live and billed** (one judge call per label, no generation) and is
    reachable from neither `make check` nor `make test-eval`.

**Part F — tests**

24. `tests/devtool/test_labels.py` — append/read round-trip; `latest_by_comparison` returns the last
    label for a re-labelled comparison; a malformed line is skipped with a warning, not a crash; a
    missing file reads as empty; the JSONL is stable across writes (same keys, same order).
25. `tests/devtool/test_server_compare.py` — with a seeded run store and the committed baseline:
    - `GET /api/compare/pairs` returns only `JUDGED_ASSETS` pairs, drops byte-identical ones, and
      its payload contains **no field revealing which candidate is `a`** (assert on the exact key
      set — this is the test that stops a future refactor leaking it);
    - `first`/`second` match `presentation_swapped(comparison_id)`;
    - `POST /api/labels` with `winner_position: "first"` stores `winner == "a"` when the pair is not
      swapped and `winner == "b"` when it is — **the regression test for the swap**, and the one
      defect in this phase that would silently corrupt every number downstream;
    - a run-vs-run request with `other=` builds pairs from two runs;
    - `GET /api/labels` reflects a re-label.
26. `tests/devtool/test_compare_page.py` — Playwright, in the pattern of Phase 2a's
    `test_console_page.py`: both candidates render, the rubric is visible, clicking "Left better"
    posts `winner_position: "first"`, the page advances to the next unlabelled pair, and generated
    `bodyHtml` is in a sandboxed iframe.
27. `tests/unit/test_quality_harness.py` **already exists** and covers the harness offline. Add
    `agreement.py`'s pure parts to the offline suite the same way: the rate calculation, the tie
    accounting, and the empty case — with a scripted fake judge, never a live call. The live half
    is exercised by `make eval-agreement` by hand, exactly as `calibrate.py` is.

### Do Not Touch

- `src/promokit/**` — the service. Untouched by this entire prompt set.
- `tests/quality/baseline.py`, `judge.py`, `gate.py`, `rubrics.py`, `generate.py`, `calibrate.py`,
  `make_baseline.py`, `test_ev10_copy_quality.py`, `test_ev11_steering.py` — **the accepted Layer 2
  harness. Import from them; edit none of them.** `agreement.py` is a new file that sits alongside.
- `tests/quality/baseline/*.json` — the committed baseline. **Do not regenerate it.** Rebuilding it
  from the code under test makes the gate compare a thing to itself and pass vacuously
  (`.claude/rules/testing.md`).
- `devtool/models.py`, `client.py`, `golden.py`, `runs.py` — frozen after Phase 1.
- `devtool/server.py` **except the three compare route bodies** — the route table, the config
  handler and the run routes are frozen.
- `devtool/static/index.html`, `app.js`, `styles.css` **except the one anchor to `/compare`** —
  Phase 2a's domain. Reuse its renderers by importing them; do not rewrite them.
- `devtool/cli.py` — Phase 2b's domain. **Add no `label` or `compare` subcommand**; labelling is a
  human act and belongs in the browser.
- `Makefile`, `.gitignore`, `.dockerignore`, `pyproject.toml` — frozen after Phase 1.
  `eval-agreement` already exists.
- `README.md` — Phase 4's domain.

### Verification

```bash
make check
# → all prior tests plus tests/devtool/test_{labels,server_compare,compare_page}.py and the new
#   offline agreement tests. ruff and mypy --strict clean.

make test-eval
# → EXACTLY 186 passed, 1 skipped. Unchanged — you touched no prompt, generator or schema.

PYTHONPATH=src:tests uv run python -c "
from devtool.labels import load_all; print('labels module live:', len(load_all()))"
# → labels module live: 0     (NOT NotImplementedError — the stub is gone)

curl -s localhost:8100/api/compare/pairs?run_id=r-0001 | python3 -c "
import json,sys; p=json.load(sys.stdin)[0]
assert 'candidate_a' not in p and 'a' not in p and 'is_a' not in p, p.keys()
print('presentation order leaks nothing:', sorted(p))"
# → presentation order leaks nothing: ['already_labelled', 'asset', 'comparison_id', 'context',
#    'event_id', 'first', 'second', 'source_a', 'source_b']
```

Manual: run the service and `make console`, generate a kit for `jazz-night-full`, open
`/compare?run_id=r-0001`, label the social and email pairs against the baseline, and confirm
`devtool/labels/labels.jsonl` gains two lines with the winner already mapped to `a`/`b`.

Then the payoff — **live and billed, one judge call per label**, so label a handful first:

```bash
make eval-agreement ARGS="--limit 5"
# → ## Judge agreement (5 labels)
#   Agreement on decided pairs: 4/5 (80%)
#   Human tie, judge decided: 0    Judge tie, human decided: 0
#
#   Disagreements:
#     social:jazz-night-full — human: b ("the baseline's last-call is more urgent")
#                              judge: a ("candidate one names the price, which the rubric rewards")
```

Confirm before opening the PR: `tests/quality/baseline/` is unmodified (`git status` clean there),
`devtool/cli.py` gained no subcommand, and `make eval-agreement` is reachable from neither
`make check` nor `make test-eval`. Then follow `.claude/rules/review-gate.md` and
`.claude/rules/pull-requests.md`.
