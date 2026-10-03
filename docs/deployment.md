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

  CI now does this for you: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) pins
  `UV_PYTHON: "3.12"`, asserts the interpreter before running anything, and builds and serves this
  image on every change.
- **Dependencies come from `uv.lock`** via `uv sync --frozen`, so an image built today and one
  built next month resolve to the same versions.
- **It runs as `pwuser`**, the base image's unprivileged account. Chromium under root in a
  container is a needless privilege. `/app` is read-only to the service; it writes nothing outside
  `/tmp`.
- **`templates/` ships in the image** at `/app/templates`, with `PROMOKIT_POSTER_TEMPLATE_DIR` and
  `PROMOKIT_EMAIL_TEMPLATE_DIR` set to `/app/templates/poster` and `/app/templates/email`. This
  matters: both generators' `_template_dir()` fall back to a *repo-layout* path
  (`<package>/../../../templates/...`) that does not exist for the site-packages install the image
  performs, so without the explicit settings the poster yields an empty template set and the email
  slot fails soft on every request. Email was exactly that bug, and only the live smoke test found
  it — the offline suite runs from a checkout, where the fallback resolves. See
  [Verifying a build](#verifying-a-build).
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

docker exec promo-kit python -c \
  "from promokit.generators.email import _load_template; print(len(_load_template()))"
# → a non-zero length. Check both: email shipped with only the repo fallback and failed soft on
#   every request in the image, and no offline test could see it. CI now asserts both on each build.

docker exec promo-kit id -u
# → non-zero: not running as root

docker inspect --format '{{.State.Health.Status}}' promo-kit
# → healthy
```

### The live-key smoke test — run this by hand

This is the **one** check in the whole checklist that cannot be automated: it makes real, billed
provider calls, so it is deliberately not in CI and not in any test. Everything it exercises that
does *not* need the key — routing, fan-out, contract shape, three cadences per platform, a poster
that decodes to 1080×1350 — is already asserted offline over replayed cassettes by
`tests/integration/test_production_contract.py`. What remains is proving it against the live model,
through the container, over TLS.

Run it once against the deployed instance, after TLS is terminated in front of it:

```bash
export PROMOKIT_API_KEY=...            # the deployed key
curl -sS -o /tmp/kit.json -w 'HTTP %{http_code}  bytes: %{size_download}\n' \
  -X POST https://<host>/promokit \
  -H "Authorization: Bearer $PROMOKIT_API_KEY" -H 'Content-Type: application/json' \
  -d '{
    "event": {
      "title": "Jazz Night at the Old Mill",
      "description": "An intimate evening of live jazz featuring the Riverside Quartet.",
      "eventDate": "2026-08-01T19:00:00+01:00",
      "venue": "The Old Mill, Riverside Hall",
      "price": "£15"
    }
  }'

python3 - <<'PY'
import base64, json, struct
kit = json.load(open("/tmp/kit.json"))
assets = kit["assets"]
print({name: slot["status"] for name, slot in assets.items()})
png = base64.b64decode(assets["poster"]["imageUrl"].split(",", 1)[1])
assert png[:8] == b"\x89PNG\r\n\x1a\n", "poster is not a PNG"
print("poster:", struct.unpack(">II", png[16:24]), len(png), "bytes")
print("social:", sorted((v["platform"], v["variant"]) for v in assets["social"]["variants"]))
PY
```

**Pass condition**, all of:

1. `HTTP 200`.
2. All four slots print `ok` — `{'social': 'ok', 'poster': 'ok', 'landing': 'ok', 'email': 'ok'}`.
   A `social` slot reading `error` is the blocker-2 latency failure returning; check the per-asset
   log line for `timeout` before assuming a provider fault.
3. The poster line prints `(1080, 1350)`.
4. `social` prints six entries — three cadences for each of `instagram` and `x`.
5. Record the `bytes:` figure and check it against [Response size](#response-size--check-the-limit-in-the-other-direction) below.

Also confirm, as blocker 8's route audit: the same request without the `Authorization` header
returns `401`, and `GET /health` returns `{"status":"ok"}` without one.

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
| `PROMOKIT_EMAIL_TEMPLATE_DIR` | Set to `/app/templates/email` **in the image**. Same reason; override only to mount your own wrapper. |
| `PROMOKIT_ASSET_TIMEOUT_SECONDS` | The per-asset budget the proxy timeout must sit above — see [Proxy](#proxy-tls-timeouts-and-body-limits). |
| `PROMOKIT_RATE_LIMIT_PER_MINUTE` | Per key, per instance — see [Rate limiting](#rate-limiting). |
| `PROMOKIT_MAX_CONCURRENT_RENDERS` | The multiplier on the memory limit — see [Memory](#memory-and-sizing). |
| `PROMOKIT_POSTER_IMAGE_MAX_BYTES` | Byte cap on the hero image the renderer fetches. Raise it only if the host's own images legitimately exceed it; an over-cap image is dropped, so the symptom is a poster with no hero, not a failure. |
| `PROMOKIT_LOG_JSON` | Leave `true` in production; structured lines are what the log stack parses. |
| `PROMOKIT_LOG_LEVEL` | `INFO` emits one request line and one line per asset. Below `INFO` you lose the per-asset outcomes blocker 5's alerting reads. |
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
   zero-downtime: the host must be ready to switch in the same window, or its calls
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

Set the client-side timeout in the host to the same or slightly higher. Note the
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

Measured **against the built image** with `PROMOKIT_PROVIDER=stub` (minimal event, no hero image,
so this is a **floor**): a `POST /promokit` response was **511,360 bytes (~500KB)**, of which the
poster `imageUrl` field was 510,746 characters — the underlying PNG is 383,043 bytes at 1080×1350.
A real event image painted into the poster makes it larger, and text length barely moves it.

Reproduce the floor without a provider key:

```bash
docker run --rm -d --name promo-kit-stub --ipc=host -p 8000:8000 \
  -e PROMOKIT_API_KEY=smoke-key -e PROMOKIT_PROVIDER=stub promo-kit:local
curl -sS -o /tmp/kit.json -w 'bytes: %{size_download}\n' -X POST localhost:8000/promokit \
  -H 'Authorization: Bearer smoke-key' -H 'Content-Type: application/json' \
  -d '{"event":{"title":"Jazz Night","description":"Live jazz all evening."}}'
docker stop promo-kit-stub
```

The stub provider returns fixed non-JSON text, so `social` and `email` come back `status:"error"`
in that run — expected, and exactly why the four-`ok` assertion needs a live key.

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

## Vercel — the live deployment

promo-kit is deployed to **Vercel** as a container-image Function (beta), in the same team as
efimera ticket: project `promo-kit`, production at <https://promo-kit-ten.vercel.app>, region
`iad1`. Everything above describes the container on any host; this section is what is specific to,
or replaced by, the platform. Figures here were measured against that deployment on 2026-10-02.

### How it is built and shipped

[`vercel.json`](../vercel.json) declares the service as a container built from the repo's own
`Dockerfile` — there is no second Dockerfile for it to drift from. (A second service in the same
file is the hosted dev console; see [below](#the-hosted-dev-console).) Vercel builds the image (about two minutes)
and stores it in its registry.

```bash
vercel deploy           # preview — behind Deployment Protection; reach it with `vercel curl`
vercel deploy --prod    # production
```

Deploys are run by hand from a linked checkout (`vercel link`). Push-to-deploy is **not** wired:
connecting the GitHub repository failed at link time, most likely because Vercel's GitHub app has
no access to this private repo. Grant it access and run `vercel git connect` (or use Connect Git
in the dashboard) to enable it — after `vercel.json` is on `main`, since production deploys from it.

### What must be set on the project

| Variable | Value | Why |
|---|---|---|
| `PORT` | `8000` | Vercel routes to port 80 unless told otherwise; the image serves on 8000 as a non-root user. This must match the port in the `Dockerfile`'s `CMD`. |
| `PROMOKIT_API_KEY` | secret | Auth fails closed without it. Stored as a Vercel *Secret* variable, so it cannot be read back — keep the value in the host's own secret store. |
| `PROMOKIT_ANTHROPIC_API_KEY` | secret | Without it `social` and `email` fail soft to `status:"error"`; `poster` and `landing` still return. |

### What the platform replaces

| Section above | On Vercel |
|---|---|
| TLS termination | Automatic on every deployment URL. Nothing to configure. |
| Proxy read timeout (60s) | Not configurable as such; the Function's maximum duration is the ceiling, and its 300s default sits well above the 45s worst case. That figure is from Vercel's docs, not exercised: with no provider key set, the slowest request run there took 5.2s. |
| Request body limit (1MB) | Not configurable. The platform caps a Function's request and response bodies at **4.5MB**, so the Pydantic field bounds are the enforced line: a 2MB body with a valid key came back as a structured `400`, not a `500`, and a 5MB body was refused by the platform with `413 FUNCTION_PAYLOAD_TOO_LARGE` before reaching the service. |
| Response size | The same 4.5MB cap, against a ~530KB kit. No limit sits below the response. |
| Route exposure | `vercel.json` routes only named paths: `/health`, `/promokit` and `/promokit/*` to the service, and the console's own paths to the console. Nothing else is routed, so `/docs`, `/redoc` and `/openapi.json` get Vercel's own `404` from both. `tests/unit/test_vercel_config.py` and `tests/devtool/test_vercel_console.py` guard it. Confirmed live: the three schema paths `404`, `/health` is `200` without a key, and both POST routes are `401` without one. |
| `--ipc=host` / `--shm-size` | Neither exists here and neither was needed: 20 concurrent `POST /promokit` requests all returned a 1080×1350 poster. |
| `MEMORY=1g` | Local only. Vercel's docs give the Standard instance as 2GB / 1 vCPU, but Vercel reports this deployment as a **1GB** container service; which figure is the running Function's memory limit is not confirmed, and peak memory there is unmeasured. |

### What behaves differently

- **Scale to zero.** A container Function is stopped after 5 minutes without traffic (30 seconds
  on a preview), so the next request starts the process and relaunches Chromium.
  Measured after more than five idle minutes: `GET /health` took **4.7s** cold against 0.3s
  warm, and a `POST /promokit` (no provider key, so poster and landing only) took **5.2s** cold
  against 0.8s warm. Roughly 4.5s of cold start, then, on top of a live request's ~20s. At
  the centre's volume most requests will start cold; the host's client timeout must allow for
  it.
- **The in-process rate limit is weaker here.** Its counters reset on every cold start and are per
  instance, and Vercel adds instances under load, so `PROMOKIT_RATE_LIMIT_PER_MINUTE` is no longer
  a dependable spend bound. The dependable one is a rate-limit rule in the Vercel Firewall on
  `/promokit*`. **Not yet configured.**
- **Logs are per instance, not per request.** Vercel broadcasts the container's stdout to every
  in-flight request of an instance; the `correlation_id` on each structured line is what ties a
  line to its request.
- **Alerting is still open.** The `event="asset"` lines land in Vercel's runtime logs, but nothing
  pages on a sustained `status:"error"` rate yet (blocker 5).
- **Image storage is billed** per GB in the container registry, and each deploy stores a new
  image. Prune old ones with `vercel vcr image ls` / `rm`.

### The hosted dev console

The dev console (`devtool/`) is deployed as a **second service in the same project**, so every
deployment — production and each preview — comes with a console already pointed at that
deployment's own API. It is a test tool for trusted testers, not part of the product: it has its
own image (`Containerfile`), and nothing of it is in the service image.

- **Where.** The site root: <https://promo-kit-ten.vercel.app/>. The service keeps `/health` and
  `/promokit*`; the console has `/`, `/compare`, `/login`, `/logout`, `/api/*` and `/static/*`.
- **How it reaches the API.** Through a Vercel service binding, which fills
  `PROMOKIT_CONSOLE_BASE_URL` with a private URL for the same deployment. It presents the
  project's `PROMOKIT_API_KEY` like any other host.
- **Who can use it.** Only the testers named in `PROMOKIT_CONSOLE_TESTERS`. Without that variable
  and `PROMOKIT_CONSOLE_SESSION_SECRET` the console container refuses to start — it never serves
  open — and the API is unaffected.

| Variable | Value | Why |
|---|---|---|
| `PROMOKIT_CONSOLE_TESTERS` | secret, `name:code,name:code` | One entry per tester. Names are lowercase letters, digits, `_` and `-`; codes are at least 16 characters. |
| `PROMOKIT_CONSOLE_SESSION_SECRET` | secret, 32+ characters | Signs the session cookie. Changing it logs everyone out. |
| `DATABASE_URL` | set by a Marketplace Postgres | Where runs and labels are kept. **Without it they are kept in a SQLite file inside the container and are lost whenever it scales to zero.** |
| `PROMOKIT_CONSOLE_DAILY_RUN_LIMIT` | optional, default `50` | Runs per tester per UTC day. |

**Adding or removing a tester.** Vercel cannot show a secret back, so keep the full list somewhere
safe, then replace the variable and redeploy:

```bash
printf %s 'andy:<code>,ana:<code>' | vercel env add PROMOKIT_CONSOLE_TESTERS production --sensitive --force
vercel redeploy promo-kit-ten.vercel.app
```

`openssl rand -hex 12` makes a suitable code. A removed tester is locked out as soon as the new
deployment is live, whatever their cookie says, and replacing a tester's code ends the sessions
opened with the old one — which is the remedy if a code leaks. Logging out only clears the cookie
in that browser; a copied cookie stays valid until its code changes or its seven days run out.

**Getting the labels out.** *export labels* in the console header (or `GET /api/labels/export`
with a session) downloads every tester's labels as `labels.jsonl` lines. Any logged-in tester can
do this, so testers judge blind in the console but are trusted not to read the export first. Each
export has all labels again. Add only the new lines to `devtool/labels/labels.jsonl` and commit
the file. `make eval-agreement` reads that file. The procedure is in
[`console-guide.md`](console-guide.md#11-put-the-labels-into-the-repository).

**What to know.**

- Every project variable is visible to both services, so the console's container also holds
  `PROMOKIT_ANTHROPIC_API_KEY`. It never uses it; Vercel has no per-service variables to keep it
  out.
- A tester can spend provider credit. The daily limit bounds it per tester; it needs the database
  to hold across cold starts, because with the in-container SQLite file the count resets with it.
- A failed console build fails the whole deployment, including the API's. That is the cost of the
  two shipping together.
- On a preview deployment the console sits behind Vercel's own login as well as its own.

---

## Health, readiness and liveness

`GET /health` returns `{"status":"ok"}` with no auth and no dependencies — it does not touch the
provider or launch a browser, so it answers "is this process serving?" and nothing more.

- The image's `HEALTHCHECK` probes it every 30s (5s timeout, 20s start period, 3 retries).
- Point the platform's readiness **and** liveness probes at the same path.
- Because it is a liveness signal only, a green `/health` does **not** mean assets are being
  generated successfully. Blocker 5's per-asset error-rate alerting is what catches a silent 100%
  failure rate; do not treat the healthcheck as covering it.
