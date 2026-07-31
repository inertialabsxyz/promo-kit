# promo-kit — Deployment

How to build, run and operate the container. Closes blocker 1 (no deployable artifact) and the
operational half of blocker 8 in [`production-checklist.md`](production-checklist.md); implements
NFR-8 (portability) and NFR-6 (security), and
[architecture §9](promo-kit-architecture.md#9-deployment) / [§10](promo-kit-architecture.md#10-security--compliance).

promo-kit is stateless (D1): no database, no object store, no job queue. An instance holds nothing
that another instance needs, so scaling out is adding instances behind the proxy — with the one
caveat in [Rate limiting](#rate-limiting) below.

---

## The image

`Dockerfile` builds a single container from `mcr.microsoft.com/playwright/python:v1.61.0-noble`.

- **Chromium ships in the image.** The base tag matches the `playwright` version pinned in
  `uv.lock` (1.61.0), and `playwright install chromium` runs at *build* time. Nothing is
  downloaded at boot, so a cold start is not a browser download and an outbound-restricted network
  does not break poster rendering (FR-3, NFR-8).
- **Python is 3.12** — the base image's interpreter. `pyproject.toml` declares
  `requires-python = ">=3.11"` and mypy targets `3.11`, so 3.12 satisfies both. The local
  development `.venv` is 3.14, which no Playwright base image ships;
  `UV_PYTHON_DOWNLOADS=never` keeps uv on the base image's interpreter, so the image's Python
  version is a property of the base tag alone. The gate has been run on 3.12 — `ruff format
  --check`, `ruff check`, `mypy` and the full unit + integration suite are all green there, not
  only on the 3.14 development venv. **CI must pin 3.12** so it stays that way (blocker 1,
  blocker 7):

  ```bash
  UV_PROJECT_ENVIRONMENT=/tmp/promokit-venv312 uv run --python 3.12 --extra dev \
    pytest tests/unit tests/integration
  ```
- **Dependencies come from `uv.lock`** via `uv sync --frozen`, so an image built today and one
  built next month resolve to the same versions.
- **It runs as `pwuser`**, the base image's unprivileged account. Chromium under root in a
  container is a needless privilege. `/app` is read-only to the service; it writes nothing outside
  `/tmp`.
- **`templates/` ships in the image** at `/app/templates`, and `PROMOKIT_POSTER_TEMPLATE_DIR` is
  set to `/app/templates/poster`. This matters: `poster._template_dir()` falls back to a
  *repo-layout* path (`<package>/../../../templates/poster`) that does not exist for the
  site-packages install the image performs, so without the explicit setting the fallback would
  silently yield an empty template set. See [Verifying a build](#verifying-a-build).
- **No secret is baked in.** `.env` is gitignored, untracked, and excluded by `.dockerignore`
  along with `tests/`, `docs/`, `.git/`, `.venv/`, `prompts/` and the tool caches. See
  [Secrets](#secrets).

### Build and run

```bash
make docker-build            # docker build -t promo-kit:local .
export PROMOKIT_API_KEY=...           # the key clients present
export PROMOKIT_ANTHROPIC_API_KEY=... # the provider key, server-side only
make docker-run              # detached, published on :8000, memory-capped
```

Both targets take overrides: `IMAGE`, `CONTAINER`, `PORT`, `MEMORY`. `docker-run` also sets
`--ipc=host`, which Chromium requires — see [Shared memory](#shared-memory----ipchost). It passes
the two keys through from the caller's environment — it never mounts a file and never bakes a value into
the image. Follow with `docker logs promo-kit` and stop with `docker stop promo-kit`.

### Verifying a build

Offline, no provider key and no billed calls:

```bash
curl -fsS localhost:8000/health
# → {"status":"ok"}

docker exec promo-kit python -c \
  "from promokit.generators.poster import available_templates; print(available_templates())"
# → a non-empty set — the template path resolves in the image, not via the repo fallback

docker exec promo-kit id -u
# → non-zero: not running as root

docker inspect --format '{{.State.Health.Status}}' promo-kit
# → healthy
```

**Still requires a live key** (blocker 1's final item, and blocker 8's route audit): `POST
/promokit` over HTTPS with a real key returning four `status:"ok"` slots whose poster `data:` URL
decodes to a 1080×1350 PNG. That assertion also depends on the social concurrency fix, so it is
signed off during integration, not here.

---

## Configuration

Every setting is a `PROMOKIT_`-prefixed environment variable read by `pydantic-settings`, so the
container is configured entirely through the environment — nothing is baked into the image.

**The variable table and its defaults live in the README's Configuration section.** It is the
single source of truth; do not copy the defaults here, they will drift. What follows is only what
is *deployment-specific* about them.

| Variable | Why it matters in a deployment |
|---|---|
| `PROMOKIT_API_KEY` | Must be set. Auth **fails closed**: with no key configured every request is rejected `401`, so an unset value is a dead service, not an open one. |
| `PROMOKIT_ANTHROPIC_API_KEY` | Provider key, server-side only. `SecretStr`, never echoed in a response or a log line (NFR-6). |
| `PROMOKIT_POSTER_TEMPLATE_DIR` | Set to `/app/templates/poster` **in the image**. Only override it if mounting your own templates. |
| `PROMOKIT_ASSET_TIMEOUT_SECONDS` | The per-asset budget the proxy timeout must sit above — see [Proxy](#proxy-tls-timeouts-and-body-limits). |
| `PROMOKIT_RATE_LIMIT_PER_MINUTE` | Per key, per instance — see [Rate limiting](#rate-limiting). |
| `PROMOKIT_MAX_CONCURRENT_RENDERS` | The multiplier on the memory limit — see [Memory](#memory-and-sizing). |
| `PROMOKIT_LOG_JSON` | Leave `true` in production; structured lines are what the log stack parses. |
| `PROMOKIT_RECORD` | **Never set it.** A recording pass makes live, billed provider calls. |

---

## Secrets

Use the deploy platform's secret store — ECS/Fargate task-definition secrets from Secrets Manager
or SSM, Kubernetes `Secret` env refs, Fly.io `fly secrets set`, Render/Railway environment groups.
Inject them as environment variables at start.

**Do not mount a `.env` into the container.** `.env` exists for local development only; it is
gitignored, untracked and excluded by `.dockerignore`. Mounting one puts a plaintext secret on a
host filesystem, outside the audit trail and rotation tooling the platform's store gives you, for
no benefit — the process reads environment variables either way.

Nothing secret is written to a log: both keys are `SecretStr` in `Settings`, so they are masked in
reprs, and `auth.py` never echoes the presented key back.

### API key rotation

`PROMOKIT_API_KEY` is a single static shared secret. There is no per-host key and no overlap
window — accepted for one host (blocker 8), but the procedure has to be written down, so:

1. **Generate** a new key: `openssl rand -hex 32`. Treat it as opaque; nothing parses it.
2. **Store** it in the platform's secret store as a *new version*. Do not overwrite the old
   version yet — you want a rollback.
3. **Tell the host first.** Because a single key is configured at a time, the cutover is not
   zero-downtime: the ticket system must be ready to switch in the same window, or its calls
   return `401` until it does. Agree a window outside event-publishing hours.
4. **Roll the service:** point the env var at the new secret version and restart/redeploy. The
   value is read once per process via the `lru_cache`d `get_settings()`, so a restart is required
   — editing the secret alone changes nothing on a running instance.
5. **Switch the host** to the new key and confirm: one `POST /promokit` returns `200`, and a call
   with the old key returns `401`.
6. **Retire** the old secret version once the host has been green for a full day.

Rollback at any point is step 4 with the previous secret version.

**If overlapping keys become a requirement** (a second host, or zero-downtime rotation), that is a
change to `auth.py`'s single-key compare, not a deployment tweak — raise it as its own change.

### Route exposure

Every route except `GET /health` requires the key. `/health` is deliberately open (it is the
container healthcheck target and the platform's readiness/liveness probe) and returns nothing but
`{"status":"ok"}`. FastAPI also serves `/docs`, `/redoc` and `/openapi.json` unauthenticated —
schema only, no data and no generation — so **decide deliberately** whether the proxy should block
them; for a single trusted host on a private network, leaving them is reasonable, and for anything
internet-facing, block the three paths at the proxy. Confirm both facts against the live host as
part of the go-live check.

---

## Proxy, TLS, timeouts and body limits

### TLS termination — gates any run over a network

The API key crosses the wire as a bearer token in an `Authorization` header. Without TLS it is in
plaintext, readable by anything on the path, and rotation (above) becomes a permanent chore rather
than a procedure. **Terminate TLS in front of the service** — the platform's load balancer, or
Caddy/nginx in front of the container — and do not expose port 8000 directly. This is the one item
in blocker 8's hardening tail that gates a *first watched run over a network*, not just real
traffic. The service itself speaks plain HTTP and should only be reachable from the proxy.

### Timeouts

Set the proxy/gateway read timeout **above 60s**. The reasoning, from
[`docs/latency-baseline.md`](latency-baseline.md):

- `asset_timeout_seconds` is **45.0**, measured — the slowest single live completion was 25.68s
  and social projects to a ~21s median even once its platform calls are concurrent.
- The orchestrator fans the four generators out with `gather()`, so a request is ≈ the slowest
  asset, plus a small assembly and poster-encoding tail.
- 45s is therefore the worst case *before* a generator fails soft. A proxy timeout at or below it
  would cut the connection before the service's own fail-soft path could return the partial kit —
  turning a `200` with one `status:"error"` slot into a gateway error, which defeats FR-9.
- 60s gives headroom over the 45s ceiling without letting a genuinely hung request hold a
  connection indefinitely.

Set the client-side timeout in the host's ticket system to the same or slightly higher. Note the
latency baseline's own caveat: those numbers came from a laptop on local broadband, and a
container on shared infrastructure will be slower. Re-measure from the deployed instance before
tightening anything.

### Request body size

Set a request body limit at the proxy. `Settings` bounds each field (`max_title_chars` 300,
`max_description_chars` 5000, `max_short_field_chars` 512, up to `max_brand_voice_examples` ×
`max_brand_voice_chars` = 10 × 5000), so a legitimate request is comfortably under 100KB. **1MB is
a safe proxy limit** — an order of magnitude of slack over the largest well-formed request, while
still stopping a multi-megabyte body from being buffered. Rejecting oversize bodies at the proxy
keeps them off the event loop entirely; the Pydantic bounds are the second line, and they turn a
too-long field into a structured `400`, never a `500` (EV-6, FR-10).

### Response size — check the limit in the *other* direction

Every kit inlines the rendered poster as a base64 `data:` URL: a 1080×1350 PNG in the JSON of
every `POST /promokit` response, and that one field is essentially the whole payload.

Measured locally against the stub provider (minimal event, unreachable placeholder image, so this
is a **floor**): a `POST /promokit` response was **498KB**, of which the poster `imageUrl` field
was 497KB. A real event image painted into the poster makes it larger, and text length barely
moves it.

**Measure one real response against your own deployment and confirm no proxy response-body limit
sits below it:**

```bash
curl -sS -o /tmp/kit.json -w 'bytes: %{size_download}\n' \
  -X POST https://<host>/promokit \
  -H "Authorization: Bearer $PROMOKIT_API_KEY" -H 'Content-Type: application/json' \
  -d '{"event":{"title":"Jazz Night","description":"Live jazz all evening."}}'
```

Set the proxy's response buffer/body ceiling above that with room to spare — **2MB** clears the
measured floor four times over — and confirm the host
tolerates a payload of that size in whatever it stores the kit in. Architecture §9 offers an
object store as the alternative shape; it is deliberately **out of scope** for the first
deployment (it would reintroduce state, against D1), and the trigger for revisiting is exactly
this measurement coming back too large for the host.

---

## Rate limiting

`src/promokit/ratelimit.py` bounds requests **per API key** over a sliding 60-second window, from
`PROMOKIT_RATE_LIMIT_PER_MINUTE`. It is a dependency on both POST routes, declared after
`require_api_key`, so it keys on an authenticated caller. Exceeding the budget returns `429` with
a `Retry-After` header giving the seconds until the window frees up. `GET /health` carries no such
dependency and is never rate limited, so a rate-limited caller cannot take the healthcheck down
with it.

Two properties to be aware of when operating it:

- **The counters are in process, so the limit is per instance.** Behind a load balancer with N
  instances the effective ceiling is N × the configured value. Size accordingly, or set the same
  bound again at the proxy — which is worth doing anyway, since a proxy-level limit rejects before
  the request reaches the application at all. A shared store (Redis) would make the limit exact
  across instances and is deliberately **out of scope**: it reintroduces the state D1 exists
  without. The trigger for revisiting is more than one instance whose combined spend actually
  matters.
- **A value of `0` or less admits nothing.** The setting fails closed, like auth. It is not an
  "unlimited" switch; to run effectively unbounded, set a high number.

The bound is a spend control as much as an abuse control: each admitted `POST /promokit` is up to
four LLM completions and one Chromium render.

---

## Memory and sizing

`make docker-run` caps the container at **`MEMORY=1g`**, derived as:

| Component | Budget |
|---|---|
| Chromium, per concurrent render (architecture §9) | ~300MB |
| × `PROMOKIT_MAX_CONCURRENT_RENDERS` (default 2) | ~600MB |
| Python + uvicorn + FastAPI + the Playwright client | ~200MB |
| Headroom | ~200MB |
| **Total** | **~1GB** |

> **This number is provisional and must be revisited.** It is derived from architecture §9's
> ~300MB estimate, not from a measurement. Phase 2b reworks the browser lifecycle and reports a
> **measured peak RSS**; when that lands, replace the Chromium row above with the measured
> per-concurrent-render figure and re-derive `MEMORY`. Until then, treat 1GB as a starting point
> and watch actual usage on the first deployment.

`PROMOKIT_MAX_CONCURRENT_RENDERS` is the multiplier: it is what keeps peak memory a function of
configuration rather than of caller behaviour. If you raise it, raise the memory limit by ~300MB
per additional concurrent render. If the platform gives you a smaller instance, lower the renders
setting rather than hoping — a container that OOMs kills every in-flight request, whereas a queued
render just waits.

CPU: poster rendering is the only CPU-heavy step and is bursty. One vCPU is enough for the
centre's event volume; the workload is dominated by waiting on the provider, not by local compute.

### Shared memory — `--ipc=host`

`make docker-run` passes **`--ipc=host`**, and any other way you start the container must do the
equivalent. Docker's default IPC namespace gives a container a 64MB `/dev/shm`, which is below what
Chromium needs for a 1080×1350 render; it is Playwright's documented requirement for running
Chromium in a container. The failure mode is a *crash*, not slow rendering, so the poster slot fails
soft to `status:"error"` (FR-9) for a reason that is purely container configuration and invisible in
the application logs.

`--shm-size=1g` is the alternative if sharing the host's IPC namespace is unacceptable — it keeps
the namespace isolated and enlarges `/dev/shm` instead. On a platform that exposes neither (some
managed container runtimes), confirm the effective `/dev/shm` size before trusting poster output:
`docker exec promo-kit df -h /dev/shm`.

---

## Health, readiness and liveness

`GET /health` returns `{"status":"ok"}` with no auth and no dependencies — it does not touch the
provider or launch a browser, so it answers "is this process serving?" and nothing more.

- The image's `HEALTHCHECK` probes it every 30s (5s timeout, 20s start period, 3 retries).
- Point the platform's readiness **and** liveness probes at the same path.
- Because it is a liveness signal only, a green `/health` does **not** mean assets are being
  generated successfully. Blocker 5's per-asset error-rate alerting is what catches a silent 100%
  failure rate; do not treat the healthcheck as covering it.
