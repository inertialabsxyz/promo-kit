# promo-kit

promo-kit is a standalone, **stateless** HTTP service. It uses the basic details of an event to
make a set of editable marketing assets. This set is a "promo kit". The service runs independently
of a host system, and a host uses it through an HTTP API. Thus, it operates as a plugin. It does
not connect to the database or the code of the host.

The input is an event: title, description, image, date, category, and optional venue and price.
The output is four assets. You can edit each asset independently, and each asset has its own status:

- **Social copy** — announce, mid-cycle, and last-call variants for each platform (Instagram, X).
- **Poster image** — an HTML/CSS template. A headless browser renders it to PNG.
- **SEO landing content** — a meta title, a meta description, body copy, and schema.org `Event` JSON-LD.
- **Email draft** — a subject and an HTML body with an unsubscribe placeholder.

All generated output is a **draft**. A person must review, edit, and approve it. promo-kit does
not publish anything and does not keep persistent data. The host owns storage, edits, and publishing.

Full specification: `docs/promo-kit-requirements.md` · `docs/promo-kit-architecture.md`.

## Tech stack

- **Language:** Python.
- **API:** FastAPI on an ASGI server (uvicorn). Pydantic does the validation and the response schemas.
- **Orchestration:** `asyncio`. The four generators run concurrently, and each generator has its
  own timeout. If one asset fails, the request does not fail (fail-soft partial results).
- **LLM:** Anthropic is the default. It is behind a provider adapter that you can replace. Brand
  voice comes from few-shot examples.
- **Poster rendering:** Playwright (Chromium) renders HTML/CSS templates to PNG. CSS variables
  control the theme.
- **Packaging:** Docker. The image contains the Playwright Chromium runtime.

## Design principles

- **Decoupled / plugin** — the only interface is the documented HTTP API (NFR-1).
- **Draft-and-approve, always** — the service does not publish an asset automatically (D2).
- **Fail-soft** — if a generator fails, only that asset returns `status:"error"` (FR-9).
- **Deterministic where it counts** — the LLM uses a fixed model and a low, fixed temperature.
  Thus, evals are reproducible, and the LLM does not invent input facts (D2, §12).
- **Configurable** — the provider, model, prompts, poster template, and platform list are
  configuration, not code.
- **LLM is content, not control** — deterministic code does the routing, validation, and state.

## Endpoints

- `POST /promokit` — an event goes in, and a full promo kit comes out. The status is always
  `200`. Errors for each asset are in the response body.
- `POST /promokit/regenerate` — make one asset again, with an optional hint to change the result.

## Working conventions

The `.claude/rules/` directory contains the rules that you must obey. Read them before you start work:

- **`.claude/rules/testing.md`** — the quality gate, the test mandate, and the Layer 1 evals.
- **`.claude/rules/commits.md`** — the commit format and scopes. Commit each logical change automatically.
- **`.claude/rules/review-gate.md`** — start a review agent before each PR (hard gate).
- **`.claude/rules/pull-requests.md`** — draft PRs to `main` and the agent run report comment.

### Writing style

Write all documentation, explanations, rules, and prompts in Simplified Technical English
(ASD-STE100). Apply these rules:

- Write descriptive sentences of 25 words or fewer. Write procedural sentences of 20 words or fewer.
- Write paragraphs of 6 sentences or fewer.
- Use the imperative for instructions. Write one instruction in each sentence.
- Use the active voice. Use only the simple present, simple past, and simple future tenses.
- Do not use -ing forms, phrasal verbs, or contractions.
- Use each word with one meaning only. For example, write "make sure", not "ensure".
- Use "WARNING:", "CAUTION:", and "NOTE:" for precautions.

Do not change code, commands, identifiers, IDs (FR-n, EV-n), section numbers, or heading text
that other files link to.

### Phased / parallel builds

Some builds are large enough for multiple agents. If such a build divides into modules, and
each module has a different set of files, divide the specification into phased briefs. Put each
brief in a `prompts/` folder, and make each brief self-contained. Do not write one large prompt.
The delivery phases in `docs/promo-kit-architecture.md` §13 are an example. Two templates in the
repository control this procedure:

- **`.claude/templates/agent-coordination.md`** — the **methodology**. Read it first. It
  gives these steps:
  - Make the map of modules and file ownership.
  - Make the dependency graph, and use it to assign the phases.
  - Apply the rules for parallel and sequential phases.
  - Apply the Phase 1 pattern: foundation, frozen contracts, and stubs.
  - Do the final integration phase.

  The output is one file for each phase and a `prompts/README.md` schedule.
- **`.claude/templates/agent-prompts.md`** — the **scaffold**. It shows the shape of one complete
  prompt set. The set has a sequence diagram. For each phase, it has the Branch, Context, Task,
  Do Not Touch, and Verification parts.

These rules always apply:

- Keep one source of truth. Phase files refer to sections of the specification. They do not
  copy the specification.
- Make each prompt self-contained. An agent does not read the prompt of a different agent.
- Give each agent a different set of files. The "Do Not Touch" list enforces this.
- Write the stubs first. Phase 1 makes stubs for the modules of later phases.
- Freeze the shared contracts (types, schema, config) in Phase 1.
- A consumer uses a mock of the stub of a producer. It does not implement the producer.
- Give concrete verification: commands and the expected output.
- Run phases in sequence by default. Run phases in parallel only if you can show that they are independent.

### Quality gate

`make check` (lint, type-check, and test) **must pass before each commit**. There are no
exceptions. If it fails, find the cause and repair it before you continue. For each change to a
prompt, generator, response schema, or provider adapter, `make test-eval` must also pass before
you open a PR. `make test-eval` runs the Layer 1 deterministic evals over the golden set.

### Golden rules

- Each feature commit must include a test. Each bug fix must include a regression test.
- The requirements are the source of truth. Implement exactly what `docs/` specifies, and nothing more.
- The base path must operate without an optional step. Enrichment is optional (opt-in), for
  example brand-voice links and LLM-polished landing copy. If enrichment fails, the base path
  continues to operate (graceful degradation).
- Validate untrusted input at the API boundary. Trust internal types.
- Keep provider keys on the server only. Do not show them in responses or logs.
