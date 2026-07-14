# Commits

**Gate:** `make check` (lint + type-check + test) must pass before every commit. No exceptions.

**Auto-commit:** Commit each logical change as it is completed, without waiting to be asked. Use judgment to determine when a change is coherent and complete — do not commit mid-feature or bundle unrelated changes.

**Message format:** `type(scope): short description`

- `type` — `feat`, `fix`, `refactor`, `test`, `docs`, `chore`
- `scope` — the package or module. Common scopes:
  - App layers: `api`, `orchestrator`, `providers`, `config`
  - Asset generators: `social`, `email`, `landing`, `poster`
  - Cross-cutting: `schemas`, `auth`, `prompts`, `evals`, `tests`, `docs`, `repo`, `ci`
- Description — imperative, lowercase, no period. 72 characters total max.

```
feat(social): add announce/mid/lastcall variants per platform
fix(orchestrator): surface per-asset error status on generator timeout
refactor(providers): move Anthropic adapter behind LLMProvider protocol
test(landing): assert schema.org Event JSON-LD required properties
docs(repo): document POST /promokit response contract
```

**Scope:** One logical change per commit. Don't bundle unrelated fixes.
</content>
