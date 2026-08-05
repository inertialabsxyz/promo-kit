# Step 2d — Phase 2d: Deployable artifact & operational hardening

**Branch:** `feat/prod-phase-2d-deploy-hardening`
**Depends on:** Phase 1 merged to main
**Runs in parallel with:** Phase 2a (Social), 2b (Poster), 2c (Observability)

**Prompt:**

You are making promo-kit **deployable**. Read `docs/production-checklist.md` **Blocker 1** (no
deployable artifact) and **Blocker 8** (operational hardening), plus **requirements NFR-8**
(portability — a small containerised Python service bundling the Playwright Chromium runtime),
**NFR-6** (security), and **architecture §9** ("Deployment") and **§10** ("Security & compliance").

Today the only way to run promo-kit is `uv run uvicorn` from a checkout. **There is no
`Dockerfile`.** That is the single most mechanical gap in the project and the one that makes every
other production item untestable.

### Context (what you can rely on)

- `src/promokit/ratelimit.py` — **your stub**, created by Phase 1 as an inert no-op marked
  `# Phase 2d stub — owner implements`, exposing a FastAPI dependency that currently allows every
  request. **`app.py` already applies it to both POST routes.** Yours to implement; keep the
  signature stable, because `app.py` is frozen.
- `src/promokit/config.py` (**frozen**) — Phase 1 froze `rate_limit_per_minute`. Read it; add
  nothing. Every setting is a `PROMOKIT_`-prefixed env var via `pydantic-settings`, so the
  container is configured entirely through the environment.
- `src/promokit/auth.py` (**frozen**) — bearer API-key auth on both generation endpoints:
  constant-time compare, **fails closed** when no key is configured, never echoes the key.
  `GET /health` is deliberately unauthenticated and is your container healthcheck target.
- `src/promokit/generators/poster.py` — `_template_dir()` uses `Settings.poster_template_dir` when
  it exists, otherwise falls back to `Path(__file__).parents[3] / "templates" / "poster"` — a
  **repo-layout** path that will not exist under a site-packages install. Set
  `PROMOKIT_POSTER_TEMPLATE_DIR` explicitly in the image. This is **configuration, not code**: do
  not edit `poster.py`, which belongs to Phase 2b this step.
- `Makefile` — yours to extend. Has `check`, `lint`, `typecheck`, `test`, `test-unit`,
  `test-integration`, `test-eval`, `fix`, `install` (`uv sync --extra dev` + `playwright install
  chromium`).
- `pyproject.toml` — declares `requires-python = ">=3.11"`; mypy targets `3.11`. **The local
  `.venv` is Python 3.14**, so the gate has never run on the version the container will use.
- Phase 2b is concurrently reworking the browser lifecycle and will report **peak RSS** in its PR
  description. You size the container from that number — see task 3.

### Your Task

1. **Write the `Dockerfile`** (NFR-8, architecture §9). Base it on a Playwright Python image (e.g.
   `mcr.microsoft.com/playwright/python`) so Chromium and its system libraries ship **in the
   image** — `playwright install chromium` must be baked in at build time, never run at boot. Pin
   the Python version and make it agree with `pyproject.toml` and the mypy target; if you settle on
   a version other than the local 3.14, say so in your PR description so Phase 3 can pin CI to the
   same one. Run as a **non-root** user — Chromium under root in a container is a needless
   privilege. Add a `.dockerignore` excluding `.venv/`, `.git/`, caches, `tests/`, `prompts/` and
   `.env`. Entry point: uvicorn serving `promokit.app:app`.
2. **Make the template path work in the image.** Copy `templates/` into the image and set
   `PROMOKIT_POSTER_TEMPLATE_DIR` so `_template_dir()` resolves without relying on its repo-layout
   fallback. Verify at runtime, not just at build: `available_templates()` must be non-empty inside
   the running container.
3. **Add a healthcheck and size the container.** Wire `HEALTHCHECK` to `GET /health` (expects
   `{"status":"ok"}`, no auth). Set a memory limit derived from Phase 2b's reported peak RSS plus
   headroom — architecture §9 budgets ~300MB for Chromium alone, but the real figure is
   per-concurrent-render. If Phase 2b has not merged yet, use §9's ~300MB plus the Python baseline
   and note in `docs/deployment.md` that the number must be revisited against their measurement.
4. **Add Makefile targets** — `docker-build` and `docker-run` — so the image is exercised the same
   way by a human and by CI. Do not change the existing targets.
5. **Implement rate limiting** (`src/promokit/ratelimit.py`, Blocker 8). Bound requests per API key
   per window from `Settings.rate_limit_per_minute`. An in-process limiter is correct and
   sufficient here — the service is stateless and single-region, and a shared store (Redis) would
   reintroduce state, which is out of scope. Exceeding the limit returns **429** with a
   `Retry-After` header. `GET /health` must never be rate limited. Keep the dependency signature
   Phase 1 wired into `app.py`.
6. **Write `docs/deployment.md`** covering: building and running the image; the full environment
   variable table (mirroring the README's Configuration section — reference it, do not duplicate
   the defaults); **TLS termination**, which per the checklist gates *any* run over a network,
   since without it the bearer API key crosses in plaintext; proxy timeouts set above the worst
   -case request duration from `docs/latency-baseline.md`; the **API-key rotation procedure** (a
   single static `PROMOKIT_API_KEY` with no per-host key is accepted for one host, but the
   rotation steps must be written down); a request body size limit at the proxy; and the response
   -size note — every kit inlines the poster as a base64 `data:` URL, so measure one real response
   and confirm no proxy body limit sits below it.
7. **Tests.** `tests/integration/` — the limiter returns 429 after the configured number of
   requests, includes `Retry-After`, resets after the window, is applied **per key** rather than
   globally, and never applies to `GET /health`. Make the test drive the limit from a low
   `Settings` override rather than sending hundreds of requests.

### Do Not Touch

- `src/promokit/app.py` — **frozen**; Phase 1 already applied your dependency to both POST routes.
  If you think you need to edit it, your `ratelimit.py` signature drifted — fix that instead.
- `src/promokit/config.py`, `schemas.py`, `brandvoice.py`, `auth.py`, `generators/base.py` —
  **frozen**; read only. In particular **do not change the auth mechanism** — it is correct and
  covered by tests. Documenting rotation is your task; redesigning auth is not.
- `src/promokit/generators/**` — other phases'. Especially `poster.py`: the container template path
  is solved with an env var, not a code change.
- `src/promokit/{browser,observability}.py` — Phase 2b/2c stubs; leave as stubs.
- `src/promokit/orchestrator.py`, `providers/**` — Phase 2c's this step.
- `README.md` — **Phase 3's**. Put deployment content in `docs/deployment.md`; Phase 3 links it.
- `.github/**` — Phase 3's. You add Makefile targets; they wire CI.
- `tests/eval/cassettes/**` — replay only; do not record.
- **Do not add** an object store, a job queue, a multi-region setup, or a shared rate-limit backend
  — all explicitly deferred in `docs/production-checklist.md` §"Explicitly out of scope", each with
  its own trigger.

### Verification

```bash
make check
# → all green, including the new rate-limit tests

make docker-build
# → image builds; Chromium is present in the image, not downloaded at runtime

make docker-run
# → container starts; then, against the running container:

curl -fsS localhost:8000/health
# → {"status":"ok"}

docker exec <container> python -c "
from promokit.generators.poster import available_templates; print(available_templates())"
# → a non-empty set — the template path resolves inside the image, not via the repo fallback

docker exec <container> id -u
# → non-zero: not running as root

for i in $(seq 1 100); do curl -s -o /dev/null -w '%{http_code} ' \
  -X POST localhost:8000/promokit -H "Authorization: Bearer $PROMOKIT_API_KEY" \
  -H 'Content-Type: application/json' -d '{"event":{"title":"t","description":"d"}}'; done
# → 200s then 429s once the configured per-minute limit is exceeded
```

Note: the **full four-slot smoke test** against a live key is deliberately **not** your
verification — it depends on Phase 2a's social fix, which is merging in parallel. Phase 3 validates
it end to end. Confirm your image builds and serves; leave the cross-phase assertion to
integration. Do not implement social concurrency, the browser pool, observability, or CI.
