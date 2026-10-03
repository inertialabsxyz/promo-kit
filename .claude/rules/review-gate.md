# Review Gate

After you complete a feature or a bug fix, and before you open a PR, you **must** start a review
agent. The review agent examines the work against the source requirements. This gate is
mandatory, the same as `make check`.

## When to start the review agent

Start the review agent one time, when these conditions are true:
- All implementation commits are complete.
- `make check` passes on the current branch.
- You are ready to open the PR.

## How to start the review agent

Use the `Agent` tool. Give it a prompt that includes these items:
1. The requirements or architecture document, and the section that specifies the requirements
2. The files that changed
3. A summary of the implementation, in one sentence

**Template:**

```
Agent({
  description: "Requirements review: <feature name>",
  prompt: """
You are a review agent for promo-kit. Examine a completed implementation against its source
requirements. Repair each gap that you find, and commit the repairs.

## What was implemented
<one-sentence summary of the feature/fix>

## Requirements source
Read the requirements in docs/promo-kit-requirements.md, section "<FR-N / EV-N / §N>".
If the section names a component, also read docs/promo-kit-architecture.md for that component.

## Files changed
<list the changed files, e.g. src/promokit/generators/social.py, src/promokit/orchestrator.py>

## Your task
1. Read the named requirements sections.
2. Read each changed file.
3. For each requirement in the section, make sure that the implementation is complete.
4. If you find a gap, repair it. Then run `make check` and make sure that it passes.
5. If the change touches a prompt, generator, response schema, or provider adapter, also run
   `make test-eval`. Make sure that the applicable Layer 1 eval (EV-N) passes.
6. If you made repairs, commit each repair with this message: fix(scope): <description>

Do not refactor, rename, or improve code more than the requirements specify.
Do not add features that the requirements section does not specify.
If make check fails after your repair, find the cause and repair it before you commit.

## Your output

Send a structured markdown report. Use exactly this format:

### Requirements Checked
- <requirement 1> — PASS / FAIL / FIXED
- <requirement 2> — PASS / FAIL / FIXED
...

### Gaps Found
<bullet list of gaps, or "None">

### Fixes Made
<bullet list of commits made, each with message and one-line description, or "None">

### Quality Gate
`make check`: PASS / FAIL
`make test-eval`: PASS / FAIL / N/A
"""
})
```

Keep the report that the review agent sends. You must put it in the PR comment.

## What the review agent examines

- Each requirement bullet in the specification section (FR-N / NFR-N / EV-N) has an implementation.
- The Pydantic models and response schemas that the specification defines exist and have the correct fields.
- The generation and enforcement logic that the specification names is in the correct module.
- The tests that the specification requires exist and pass. The applicable Layer 1 eval covers the change.
- No behaviour that the specification requires is missing or is only a stub.
- Each new behaviour has a minimum of one test. Each bug fix has a regression test that finds the bug.
- The fail-soft and determinism invariants are kept:
  - If a generator fails, the other assets still return (partial results).
  - The model is fixed and the temperature is fixed.
  - The output does not contain invented facts.

The review agent does **not** open the PR. When it sends its report, open the draft PR.
