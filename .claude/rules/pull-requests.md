# Pull Requests

Push the branch and open a PR automatically when these conditions are true:

1. All commits on the branch are complete.
2. `make check` passes.
3. `make test-eval` passes.
4. The review agent sent its report.

`make test-eval` is the gate before a PR. It runs the Layer 1 deterministic contract evals over
the golden set (requirements §12). It is not part of `make check` because it runs the full
pipeline (LLM and Playwright) and is slower. But it must pass before you open a PR. This is
very important for each change to a prompt, a generator, the response schema, or a provider adapter.

- **Target:** always `main`
- **State:** always open the PR as a **draft**
- **Title:** `type(scope): short description`. Use the same convention as the commit that
  started the work (see `.claude/rules/commits.md`).
- **Body:** give a summary of the changes as bullet points from the commits. Refer to the
  applicable section of the requirements or architecture, or to the delivery phase. For example:
  _Implements Phase 2 — Social, `docs/promo-kit-architecture.md` §13; satisfies FR-2, EV-2_

```bash
git push -u origin <branch>
gh pr create --draft --base main --title "..." --body "..."
```

## Agent Run Report (PR comment)

Immediately after you make the PR, add an agent run report as a PR comment. Make the report
from these two sources:

1. `git log main..HEAD --oneline` — the implementation commits
2. The report that the review agent sent to you before

```bash
gh pr comment <PR-number> --body "$(cat <<'EOF'
## Agent Run Report

### Implementation Commits
- <commit hash> <commit message>
- ...

### Review Report
<paste the review agent's full structured output here>
EOF
)"
```

This comment is the permanent record of the work of each agent on this branch. You must add
it before the branch is complete.
