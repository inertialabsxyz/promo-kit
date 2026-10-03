# Commits

**Gate:** `make check` (lint, type-check, and test) must pass before each commit. There are no exceptions.

**Auto-commit:** Commit each logical change when it is complete. Do not wait for a request. Decide
when a change is coherent and complete. Do not commit a feature that is not complete. Do not put
unrelated changes in one commit.

**Message format:** `type(scope): short description`

- `type` — `feat`, `fix`, `refactor`, `test`, `docs`, `chore`
- `scope` — the package or the module. These are the usual scopes:
  - App layers: `api`, `orchestrator`, `providers`, `config`
  - Asset generators: `social`, `email`, `landing`, `poster`
  - Cross-cutting: `schemas`, `auth`, `prompts`, `evals`, `tests`, `docs`, `repo`, `ci`
- Description — use the imperative and lowercase letters. Do not put a period at the end. The
  maximum length of the full line is 72 characters.

```
feat(social): add announce/mid/lastcall variants per platform
fix(orchestrator): surface per-asset error status on generator timeout
refactor(providers): move Anthropic adapter behind LLMProvider protocol
test(landing): assert schema.org Event JSON-LD required properties
docs(repo): document POST /promokit response contract
```

**Scope:** Put one logical change in each commit. Do not put unrelated fixes in one commit.
