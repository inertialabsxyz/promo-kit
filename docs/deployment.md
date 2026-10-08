# promo-kit — Deployment

This document tells you how to build, run and operate the container. It closes blocker 1, "no
deployable artifact", in [`production-checklist.md`](production-checklist.md). It also closes the
operational half of blocker 8 in that file. It implements NFR-8 for portability and NFR-6 for
security, and [architecture §9](promo-kit-architecture.md#9-deployment) /
[§10](promo-kit-architecture.md#10-security--compliance).

promo-kit is stateless (D1). It has no database, no object store and no job queue. An instance
holds nothing that a different instance needs. Thus, to scale out, add more instances behind the
proxy. One caveat applies. Refer to [Rate limiting](#rate-limiting) below.

---

## The image

The `Dockerfile` builds a single container from `mcr.microsoft.com/playwright/python:v1.61.0-noble`.

- **Chromium is in the image.** The base tag matches the `playwright` version that `uv.lock` pins
  (1.61.0). The command `playwright install chromium` runs at *build* time. The container downloads
  nothing at boot. Thus a cold start does not include a browser download. Also, a network with
  restricted outbound access does not stop the poster render (FR-3, NFR-8).
- **Python is 3.12.** This is the interpreter of the base image. `pyproject.toml` declares
  `requires-python = ">=3.11"`, and mypy targets `3.11`. Version 3.12 satisfies both. The local
  development `.venv` is 3.14, and no Playwright base image has 3.14.
  `UV_PYTHON_DOWNLOADS=never` keeps uv on the interpreter of the base image. Thus only the base
  tag sets the Python version of the image.

  The gate ran on 3.12. All of these checks are green on 3.12, not only on the 3.14 development
  venv:

  - `ruff format --check`
  - `ruff check`
  - `mypy`
  - the full unit and integration suite

  **CI must pin 3.12** so that this stays true (blocker 1, blocker 7):

  ```bash
  UV_PROJECT_ENVIRONMENT=/tmp/promokit-venv312 uv run --python 3.12 --extra dev \
    pytest tests/unit tests/integration
  ```

  CI now does this for you. [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) pins
  `UV_PYTHON: "3.12"`. It asserts the interpreter before it runs other steps. It also builds and
  serves this image on each change.
- **Dependencies come from `uv.lock`** through `uv sync --frozen`. Thus an image that you build
  today and an image that you build next month resolve to the same versions.
- **The service runs as `pwuser`.** This is the unprivileged account of the base image. Chromium as
  root in a container has a privilege that it does not need. `/app` is read-only to the service.
  The service writes nothing outside `/tmp`.
- **`templates/` is in the image** at `/app/templates`. The image sets
  `PROMOKIT_POSTER_TEMPLATE_DIR` to `/app/templates/poster`. It sets
  `PROMOKIT_EMAIL_TEMPLATE_DIR` to `/app/templates/email`. These settings are important.

  Without them, the `_template_dir()` function of each generator uses a *repo-layout* path as a
  fallback (`<package>/../../../templates/...`). That path does not exist for the site-packages
  install in the image. Thus the poster gets an empty template set, and the email slot fails soft
  on each request. Email had exactly this bug, and only the live smoke test found it. The offline
  suite runs from a checkout, where the fallback path resolves. Refer to
  [Verifying a build](#verifying-a-build).
- **The image contains no secret.** `.env` is gitignored and untracked. `.dockerignore` excludes
  it. `.dockerignore` also excludes `tests/`, `docs/`, `.git/`, `.venv/`, `prompts/` and the tool
  caches. Refer to [Secrets](#secrets).

### Build and run

```bash
make docker-build            # docker build -t promo-kit:local .
export PROMOKIT_API_KEY=...           # the key clients present
export PROMOKIT_ANTHROPIC_API_KEY=... # the provider key, server-side only
make docker-run              # detached, published on :8000, memory-capped
```

Both targets accept these overrides:

- `IMAGE`
- `CONTAINER`
- `PORT`
- `MEMORY`

`docker-run` also sets `--ipc=host`, because Chromium requires it. Refer to
[Shared memory](#shared-memory----ipchost). `docker-run` passes the two keys through from the
environment of the caller. It never mounts a file, and it never puts a value into the image.

To see the logs, run `docker logs promo-kit`. To stop the container, run `docker stop promo-kit`.

### Verifying a build

This check is offline. It needs no provider key, and it makes no billed calls.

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

CAUTION: This test makes real provider calls, and these calls are billed.

This is the **one** check in the full checklist that you cannot automate. It makes real, billed
provider calls. For this reason, it is deliberately not in CI and not in a test.

`tests/integration/test_production_contract.py` already asserts offline, over replayed cassettes,
all the items that do *not* need the key:

- routing
- fan-out
- contract shape
- three cadences for each platform
- a poster that decodes to 1080×1350

The task that remains is to prove these items against the live model, through the container, over
TLS.

1. Terminate TLS in front of the deployed instance.
2. Run the test one time against that instance:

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

**Pass condition.** All of these must be true:

1. The result is `HTTP 200`.
2. All four slots print `ok`: `{'social': 'ok', 'poster': 'ok', 'landing': 'ok', 'email': 'ok'}`.
   If the `social` slot shows `error`, the blocker-2 latency failure is back. Before you assume a
   provider fault, look for `timeout` in the log line for that asset.
3. The poster line prints `(1080, 1350)`.
4. `social` prints six entries. These are three cadences for `instagram` and three for `x`.
5. Record the `bytes:` figure. Compare it with
   [Response size](#response-size--check-the-limit-in-the-other-direction) below.

Also do the route audit for blocker 8. Make sure that these two facts are true:

- The same request without the `Authorization` header returns `401`.
- `GET /health` returns `{"status":"ok"}` without that header.

---

## Configuration

Each setting is an environment variable with the `PROMOKIT_` prefix. `pydantic-settings` reads
these variables. Thus you configure the container fully through the environment. No setting is
built into the image.

**The table of variables and their defaults is in the Configuration section of the README.** That
table is the single source of truth. Do not copy the defaults into this document, because the
copies will become different over time. This section gives only the data about these variables
that is *specific to deployment*.

| Variable | Why it is important in a deployment |
|---|---|
| `PROMOKIT_API_KEY` | You must set it. Auth **fails closed**. If no key is configured, the service rejects each request with `401`. Thus an unset value gives a dead service, not an open service. |
| `PROMOKIT_ANTHROPIC_API_KEY` | The provider key. It stays on the server side only. It is a `SecretStr`, and the service never echoes it in a response or a log line (NFR-6). |
| `PROMOKIT_POSTER_TEMPLATE_DIR` | The image sets it to `/app/templates/poster`. Override it only if you mount your own templates. |
| `PROMOKIT_EMAIL_TEMPLATE_DIR` | The image sets it to `/app/templates/email`. The reason is the same. Override it only if you mount your own wrapper. |
| `PROMOKIT_ASSET_TIMEOUT_SECONDS` | The time budget for each asset. The proxy timeout must be higher than this value. Refer to [Proxy](#proxy-tls-timeouts-and-body-limits). |
| `PROMOKIT_RATE_LIMIT_PER_MINUTE` | The limit applies to each key, in each instance. Refer to [Rate limiting](#rate-limiting). |
| `PROMOKIT_MAX_CONCURRENT_RENDERS` | The multiplier on the memory limit. Refer to [Memory](#memory-and-sizing). |
| `PROMOKIT_POSTER_IMAGE_MAX_BYTES` | The byte limit on the hero image that the renderer fetches. Increase it only if the valid images of the host are larger than this limit. The renderer drops an image that is larger than the limit. Thus the symptom is a poster with no hero image, not a failure. |
| `PROMOKIT_LOG_JSON` | Keep it `true` in production, because the log stack parses structured lines. |
| `PROMOKIT_LOG_LEVEL` | `INFO` writes one line for each request and one line for each asset. Below `INFO`, you lose the outcome line for each asset. The alerts for blocker 5 read these lines. |
| `PROMOKIT_RECORD` | **Never set it.** A record pass makes live provider calls, and these calls are billed. |

---

## Secrets

Use the secret store of the deploy platform. Examples:

- ECS/Fargate task-definition secrets from Secrets Manager or SSM
- Kubernetes `Secret` env refs
- Fly.io `fly secrets set`
- Render/Railway environment groups

Inject the secrets as environment variables at start.

WARNING: **Do not mount a `.env` file into the container.** `.env` is for local development only.
It is gitignored and untracked, and `.dockerignore` excludes it. A mounted `.env` file puts a
plaintext secret on a host filesystem. That location is outside the audit trail and the rotation
tools that the platform store gives you. This gives no benefit, because the process reads
environment variables in each case.

The service writes no secret to a log. Both keys are `SecretStr` in `Settings`, so reprs mask them.
Also, `auth.py` never echoes the presented key back.

### API key rotation

`PROMOKIT_API_KEY` is a single static shared secret. There is no key for each host, and there is no
overlap window. This is acceptable for one host (blocker 8). But the procedure must be documented.
This is the procedure:

1. **Generate** a new key with `openssl rand -hex 32`. Treat the key as opaque, because nothing
   parses it.
2. **Store** the key in the secret store of the platform as a *new version*. Do not overwrite the
   old version yet, because you need it for a rollback.
3. **Tell the host first.** Only one key can be configured at a time. Thus the cutover is not
   zero-downtime. The host must be ready to switch in the same window. If it is not ready, its calls
   return `401` until it switches. Agree on a window outside the hours when events are published.
4. **Roll the service.** Point the env var to the new secret version. Then restart or redeploy.
   Each process reads the value one time, through the `lru_cache`d `get_settings()`. Thus a restart
   is necessary. If you only edit the secret, an instance that runs now does not change.
5. **Switch the host** to the new key. Then confirm that one `POST /promokit` returns `200`. Also
   confirm that a call with the old key returns `401`.
6. **Retire** the old secret version after the host is green for one full day.

To roll back at any step, do step 4 with the previous secret version.

**Keys that overlap need a code change.** A second host or a zero-downtime rotation can make this a
requirement. That requirement is a change to the single-key compare in `auth.py`. It is not a small
change to the deployment. Make it a separate change.

### Route exposure

All routes except `GET /health` require the key. `/health` is deliberately open, because it is the
container healthcheck target. It is also the readiness and liveness probe of the platform. It
returns only `{"status":"ok"}`.

FastAPI also serves `/docs`, `/redoc` and `/openapi.json` without authentication. These paths give
the schema only. They give no data, and they do no generation. **Decide deliberately** if the proxy
blocks them:

- For a single trusted host on a private network, it is reasonable to keep them open.
- For a service that is open to the internet, block the three paths at the proxy.

As part of the go-live check, confirm both facts against the live host.

---

## Proxy, TLS, timeouts and body limits

### TLS termination — gates any run over a network

WARNING: The API key goes across the network as a bearer token in an `Authorization` header.
Without TLS, the key is in plaintext, and all devices on the path can read it. Then the rotation
procedure above becomes a permanent task, not a procedure.

**Terminate TLS in front of the service.** Use the load balancer of the platform, or Caddy or nginx
in front of the container. Do not expose port 8000 directly. In the hardening items of blocker 8,
this is the one item that gates a *first watched run over a network*. It gates more than real
traffic. The service itself uses plain HTTP. Make sure that only the proxy can reach the service.

### Timeouts

Set the read timeout of the proxy or gateway **above 60s**. The reasons come from
[`docs/latency-baseline.md`](latency-baseline.md):

- `asset_timeout_seconds` is **45.0**, and this value comes from a measurement. The slowest single
  live completion took 25.68s. The projected median for social is about 21s, also after its
  platform calls run concurrently.
- The orchestrator uses `gather()` to fan out the four generators. Thus a request takes about the
  same time as the slowest asset. Add to this a short time to assemble the kit and encode the
  poster.
- Thus 45s is the worst case *before* a generator fails soft. A proxy timeout at or below 45s cuts
  the connection before the fail-soft path of the service can return the partial kit. The result is
  a gateway error, not a `200` with one `status:"error"` slot. This defeats FR-9.
- 60s gives headroom above the 45s ceiling. But a request that is truly hung cannot keep a
  connection open for an unlimited time.

Set the client-side timeout in the host to the same value or to a slightly higher value.

NOTE: The latency baseline has its own caveat. Its numbers came from a laptop on local broadband. A
container on shared infrastructure will be slower. Measure again from the deployed instance before
you make any value tighter.

### Request body size

Set a request body limit at the proxy. `Settings` puts a limit on each field:

- `max_title_chars`: 300
- `max_description_chars`: 5000
- `max_short_field_chars`: 512
- up to `max_brand_voice_examples` × `max_brand_voice_chars` = 10 × 5000

Thus a valid request is much smaller than 100KB. **1MB is a safe proxy limit.** It gives ten times
the size of the largest well-formed request as a margin. It also stops a body of many megabytes
before the service buffers it. The proxy rejects bodies that are too large, so they never get to
the event loop. The Pydantic bounds are the second line. They change a field that is too long into
a structured `400`, never a `500` (EV-6, FR-10).

### Response size — check the limit in the *other* direction

Each kit contains the rendered poster inline as a base64 `data:` URL. Thus the JSON of each
`POST /promokit` response contains a 1080×1350 PNG. That one field is almost the full payload.

The measurement was **against the built image** with `PROMOKIT_PROVIDER=stub`. It used a minimal
event and no hero image, so the result is a **floor**. A `POST /promokit` response was
**511,360 bytes (about 500KB)**. Of this, the poster `imageUrl` field was 510,746 characters. The
PNG itself is 383,043 bytes at 1080×1350. A real event image in the poster makes the response
larger. The text length has almost no effect on the size.

To measure the floor again without a provider key, run these commands:

```bash
docker run --rm -d --name promo-kit-stub --ipc=host -p 8000:8000 \
  -e PROMOKIT_API_KEY=smoke-key -e PROMOKIT_PROVIDER=stub promo-kit:local
curl -sS -o /tmp/kit.json -w 'bytes: %{size_download}\n' -X POST localhost:8000/promokit \
  -H 'Authorization: Bearer smoke-key' -H 'Content-Type: application/json' \
  -d '{"event":{"title":"Jazz Night","description":"Live jazz all evening."}}'
docker stop promo-kit-stub
```

The stub provider returns fixed text that is not JSON. Thus `social` and `email` return
`status:"error"` in that run. This is expected. It is also the reason that the check for four `ok`
slots needs a live key.

**Measure one real response against your own deployment. Make sure that no proxy limit on the
response body is below that size:**

```bash
curl -sS -o /tmp/kit.json -w 'bytes: %{size_download}\n' \
  -X POST https://<host>/promokit \
  -H "Authorization: Bearer $PROMOKIT_API_KEY" -H 'Content-Type: application/json' \
  -d '{"event":{"title":"Jazz Night","description":"Live jazz all evening."}}'
```

Set the response buffer or body limit of the proxy above that size, with a large margin. **2MB** is
four times the measured floor. Also make sure that the host can keep a payload of that size in the
storage for the kit.

Architecture §9 gives an object store as an alternative design. That design is deliberately
**out of scope** for the first deployment, because it adds state again, against D1. The trigger to
examine it again is exactly this measurement, if the result is too large for the host.

---

## Rate limiting

`src/promokit/ratelimit.py` limits requests **for each API key** in a sliding 60-second window. The
limit comes from `PROMOKIT_RATE_LIMIT_PER_MINUTE`. The limit is a dependency on the two POST routes.
It is declared after `require_api_key`, so its key is an authenticated caller.

If a caller goes above the budget, the service returns `429` with a `Retry-After` header. This
header gives the number of seconds until the window has space again. `GET /health` has no such
dependency, and it is never rate limited. Thus a rate-limited caller cannot cause the healthcheck to
fail.

Two properties are important when you operate the limit:

- **The counters are in the process, so the limit applies to each instance.** If N instances are
  behind a load balancer, the effective ceiling is N × the configured value. Size the deployment for
  this. Alternatively, set the same limit again at the proxy. This is a good step in all cases,
  because a proxy limit rejects a request before it gets to the application. A shared store, for
  example Redis, makes the limit exact across instances. But that store is deliberately
  **out of scope**, because it adds the state that D1 excludes. The trigger to examine it again is
  more than one instance with a combined spend that is important.
- **A value of `0` or less admits no request.** The setting fails closed, as auth does. It is not a
  switch for "unlimited". To run with almost no limit, set a high number.

The limit controls spend as much as it controls abuse. Each admitted `POST /promokit` can cause up
to four LLM completions and one Chromium render.

---

## Memory and sizing

`make docker-run` limits the container to **`MEMORY=1g`**. This value comes from this table:

| Component | Budget |
|---|---|
| Chromium, for each concurrent render (architecture §9) | ~300MB |
| × `PROMOKIT_MAX_CONCURRENT_RENDERS` (default 2) | ~600MB |
| Python + uvicorn + FastAPI + the Playwright client | ~200MB |
| Headroom | ~200MB |
| **Total** | **~1GB** |

> NOTE: **This number is provisional, and you must examine it again.** It comes from the ~300MB
> estimate in architecture §9, not from a measurement. Phase 2b changes the browser lifecycle and
> reports a **measured peak RSS**. When that change is available, replace the Chromium row above
> with the measured figure for each concurrent render. Then calculate `MEMORY` again. Until then,
> use 1GB only as a first value, and monitor the actual usage on the first deployment.

`PROMOKIT_MAX_CONCURRENT_RENDERS` is the multiplier. Because of it, peak memory depends on the
configuration, not on the behaviour of callers. If you increase it, increase the memory limit by
about 300MB for each additional concurrent render.

CAUTION: A container that goes out of memory (OOM) stops all requests that are in progress. A
render in the queue only waits.

If the platform gives you a smaller instance, decrease the renders setting. Do not hope that the
memory is sufficient.

CPU: The poster render is the only step that uses much CPU, and it occurs in bursts. One vCPU is
sufficient for the event volume of the centre. Most of the workload time is a wait for the
provider, not local compute.

### Shared memory — `--ipc=host`

`make docker-run` passes **`--ipc=host`**. All other methods that start the container must do the
equivalent. The default IPC namespace of Docker gives a container a 64MB `/dev/shm`. This is less
than Chromium needs for a 1080×1350 render. Playwright documents this requirement for Chromium in a
container.

CAUTION: If `/dev/shm` is too small, the result is a *crash*, not a slow render. Thus the poster
slot fails soft to `status:"error"` (FR-9). The cause is only container configuration, and the
application logs do not show it.

If you cannot share the IPC namespace of the host, use `--shm-size=1g`. This option keeps the
namespace isolated and makes `/dev/shm` larger. Some platforms give neither option, for example some
managed container runtimes. On such a platform, confirm the effective `/dev/shm` size before you
trust the poster output: `docker exec promo-kit df -h /dev/shm`.

---

## Vercel — the live deployment

promo-kit is deployed to **Vercel** as a container-image Function (beta). It is in the same team as
efimera ticket. These are the details:

- Project: `promo-kit`
- Production: <https://promo-kit-ten.vercel.app>
- Region: `iad1`

The sections above describe the container on any host. This section gives the items that are
specific to the platform, and the items that the platform replaces. The figures in this section
come from measurements against that deployment on 2026-10-02.

### How it is built and shipped

[`vercel.json`](../vercel.json) declares the service as a container that Vercel builds from the
`Dockerfile` of the repo. Thus there is no second Dockerfile that can become different from it. A
second service in the same file is the hosted dev console. Refer to
[below](#the-hosted-dev-console). Vercel builds the image in about two minutes and stores it in its
registry.

```bash
vercel deploy           # preview — behind Deployment Protection; reach it with `vercel curl`
vercel deploy --prod    # production
```

You deploy by hand from a linked checkout (`vercel link`). Push-to-deploy is **not** connected. The
connection to the GitHub repository failed at link time. The most likely cause is that the Vercel
GitHub app has no access to this private repo. To enable push-to-deploy, do these steps:

1. Make sure that `vercel.json` is on `main`, because production deploys from it.
2. Give the Vercel GitHub app access to the repo.
3. Run `vercel git connect`, or use Connect Git in the dashboard.

### What must be set on the project

| Variable | Value | Why |
|---|---|---|
| `PORT` | `8000` | If you do not tell Vercel the port, it routes to port 80. The image serves on 8000 as a non-root user. This value must match the port in the `CMD` of the `Dockerfile`. |
| `PROMOKIT_API_KEY` | secret | Auth fails closed without it. It is stored as a Vercel *Secret* variable, so you cannot read it back. Keep the value in the secret store of the host. |
| `PROMOKIT_ANTHROPIC_API_KEY` | secret | Without it, `social` and `email` fail soft to `status:"error"`. `poster` and `landing` still return. |

### What the platform replaces

| Section above | On Vercel |
|---|---|
| TLS termination | It is automatic on each deployment URL. You do not configure it. |
| Proxy read timeout (60s) | You cannot configure it as such. The maximum duration of the Function is the ceiling. Its default of 300s is much higher than the 45s worst case. This figure comes from the Vercel docs, and no test examined it. No provider key was set, and the slowest request there took 5.2s. |
| Request body limit (1MB) | You cannot configure it. The platform limits the request and response bodies of a Function to **4.5MB**. Thus the Pydantic field bounds are the enforced line. A 2MB body with a valid key returned a structured `400`, not a `500`. The platform refused a 5MB body with `413 FUNCTION_PAYLOAD_TOO_LARGE` before it got to the service. |
| Response size | The same 4.5MB limit applies, and a kit is about 530KB. No limit is below the response size. |
| Route exposure | `vercel.json` routes only named paths. It routes `/health`, `/promokit` and `/promokit/*` to the service. It routes the paths of the console to the console. It routes no other path. Thus `/docs`, `/redoc` and `/openapi.json` get the Vercel `404` from both services. `tests/unit/test_vercel_config.py` and `tests/devtool/test_vercel_console.py` guard this behaviour. A live check confirmed this behaviour. The three schema paths return `404`, `/health` returns `200` without a key, and the two POST routes return `401` without a key. |
| `--ipc=host` / `--shm-size` | These options do not exist on Vercel, and they were not necessary. 20 concurrent `POST /promokit` requests all returned a 1080×1350 poster. |
| `MEMORY=1g` | This is for local use only. The Vercel docs give the Standard instance as 2GB / 1 vCPU. But Vercel reports this deployment as a **1GB** container service. It is not confirmed which figure is the memory limit of the Function that runs. Peak memory on Vercel is not measured. |

### What behaves differently

- **Scale to zero.** Vercel stops a container Function after 5 minutes without traffic. On a
  preview, it stops it after 30 seconds. The next request then starts the process and starts
  Chromium again. These are the measurements after more than five idle minutes:

  - `GET /health` took **4.7s** cold, against 0.3s warm.
  - A `POST /promokit` took **5.2s** cold, against 0.8s warm. No provider key was set, so only the
    poster and landing assets ran.

  Thus a cold start adds about 4.5s to the ~20s of a live request. At the volume of the centre,
  most requests will start cold. The client timeout of the host must allow for this.
- **The in-process rate limit is weaker here.** Its counters reset at each cold start, and they
  apply to each instance. Also, Vercel adds instances under load. Thus
  `PROMOKIT_RATE_LIMIT_PER_MINUTE` is no longer a dependable limit on spend. The dependable limit
  is a rate-limit rule in the Vercel Firewall on `/promokit*`. **This rule is not configured yet.**
- **Logs are for each instance, not for each request.** Vercel sends the stdout of the container to
  all in-flight requests of an instance. The `correlation_id` on each structured line connects the
  line to its request.
- **Alerting is still open.** The `event="asset"` lines go into the Vercel runtime logs. But no
  alert pages anyone on a sustained `status:"error"` rate yet (blocker 5).
- **Image storage is billed** for each GB in the container registry. Each deploy stores a new
  image. To remove old images, use `vercel vcr image ls` and `rm`.

### The hosted dev console

The dev console (`devtool/`) is deployed as a **second service in the same project**. Thus each
deployment has a console that already points to the API of that deployment. This is true for
production and for each preview. The console is a test tool for trusted testers. It is not part of
the product. It has its own image (`Containerfile`), and no part of it is in the service image.

- **Where.** The console is at the site root: <https://promo-kit-ten.vercel.app/>. The service
  keeps `/health` and `/promokit*`. The console has these paths:

  - `/`
  - `/compare`
  - `/login`
  - `/logout`
  - `/api/*`
  - `/static/*`
- **How it gets to the API.** It uses a Vercel service binding. The binding fills
  `PROMOKIT_CONSOLE_BASE_URL` with a private URL for the same deployment. The console presents the
  `PROMOKIT_API_KEY` of the project, as any other host does.
- **Who can use it.** Only the testers in `PROMOKIT_CONSOLE_TESTERS` can use it. The console
  container also needs `PROMOKIT_CONSOLE_SESSION_SECRET`. If one of these two variables is not set,
  the console container does not start. It never serves without access control. The API is not
  affected.

| Variable | Value | Why |
|---|---|---|
| `PROMOKIT_CONSOLE_TESTERS` | secret, `name:code,name:code` | One entry for each tester. Names use lowercase letters, digits, `_` and `-`. Each code has a minimum of 16 characters. |
| `PROMOKIT_CONSOLE_SESSION_SECRET` | secret, 32+ characters | It signs the session cookie. If you change it, all testers are logged out. |
| `DATABASE_URL` | set by a Marketplace Postgres | The console keeps runs and labels in this database. **WARNING: Without it, the console keeps runs and labels in a SQLite file inside the container. They are lost each time the container scales to zero.** |
| `PROMOKIT_CONSOLE_DAILY_RUN_LIMIT` | optional, default `50` | The number of runs for each tester in each UTC day. |

**Add or remove a tester.** Vercel cannot show a secret value again. Thus you must keep the full
list of testers in a safe location. To change the list, do these steps:

1. Change your copy of the full list.
2. Replace the variable with the full new list.
3. Redeploy.

```bash
printf %s 'andy:<code>,ana:<code>' | vercel env add PROMOKIT_CONSOLE_TESTERS production --sensitive --force
vercel redeploy promo-kit-ten.vercel.app
```

To make a suitable code, run `openssl rand -hex 12`.

A removed tester is locked out when the new deployment is live. The cookie of that tester has no
effect on this. If you replace the code of a tester, the sessions opened with the old code end.

WARNING: If a tester logs out, the console only clears the cookie in that browser. A copied cookie
stays valid until its code changes or until its seven days end. If a code leaks, replace that code
with the procedure above. This is the remedy for a leaked code.

**Export the labels.** Any tester who is logged in can do this step. Testers judge blind in the
console. They are trusted not to read the export first.

1. Open the page *Compare and vote*. Open *Technical details* below the list *Pairs*. Click
   *Download the votes of all testers*. Alternatively, send `GET /api/labels/export` with a
   session. You get the labels of all testers as `labels.jsonl` lines. The console calls a label
   a "vote".
2. Append the lines to `devtool/labels/labels.jsonl`.
3. Commit the file. `make eval-agreement` reads that file.

**The design of the console.** The console uses the admin design "Harbour". The rules and the
values are in `planning/admin-design-guidelines.md` of the `efimera-ticket` repository. The
Efímera Ticket admin area and the promo-tor console use the same design.

- The pages are `devtool/static/index.html` (*Make a promo kit*), `compare.html` (*Compare and
  vote*) and `login.html` (*Sign in*). The component styles are in `devtool/static/styles.css`.
- The colours and the sizes are in `devtool/static/harbour/tokens.css`. The font is Inter, in
  `devtool/static/harbour/fonts/inter-latin-wght-normal.woff2`. Its licence is `OFL.txt` in the
  same directory. The console hosts the font. It makes no request to a font service.
- These three files are copies, byte for byte, of `src/styles/admin/tokens.css` and
  `src/styles/admin/fonts/` in `efimera-ticket`, at commit
  `2915302363733eee314ead0dcbea0ed0e5a502a3`.
- CAUTION: Do not change a copy, and do not write a colour value in `styles.css`. To change a
  value, change it in `efimera-ticket` first. Then copy the files again, and update the commit
  and the checksums in `tests/devtool/test_harbour_files.py`. Update the commit in
  `tests/devtool/test_console_style.py`, in `styles.css` and in this section also.
  `test_harbour_files.py` fails if a copy is different from its recorded checksum.
- The theme follows the setting of the device (`prefers-color-scheme`). There is no switch.
- A generated email, web page or poster is not themed. The tester sees it as the recipient does.
- The labels are words for people. The `id` of each form field is the name of that field in the
  API, and the console sends the API names (`imageUrl`, `eventDate`, `brandVoiceExamples`,
  `tweakHint`) without change.
- The run ID, the correlation ID, the status code and the address of the service are in
  *Technical details* at the end of the result. Ask a tester for these values in a fault report.

**What to know.**

- WARNING: All project variables are visible to the two services. Thus the console container also
  holds `PROMOKIT_ANTHROPIC_API_KEY`. The console never uses this key. Vercel has no variables for
  one service only, so you cannot keep the key out.
- CAUTION: A tester can spend provider credit. The daily limit puts a limit on this for each
  tester. The limit needs the database to stay correct across cold starts. With the SQLite file in
  the container, the count resets with each cold start.
- CAUTION: If the console build fails, the full deployment fails. The API deployment also fails. This is the
  cost of one deployment for the two services.
- On a preview deployment, the console is behind the Vercel login and also behind its own login.

---

## Health, readiness and liveness

`GET /health` returns `{"status":"ok"}`. It needs no auth, and it has no dependencies. It does not
call the provider, and it does not start a browser. Thus it tells you only if the process serves
requests.

- The `HEALTHCHECK` of the image probes it every 30s. The timeout is 5s, the start period is 20s,
  and the number of retries is 3.
- Point the readiness probe **and** the liveness probe of the platform to the same path.
- It is a liveness signal only. Thus a green `/health` does **not** mean that the service generates
  assets correctly. The per-asset error-rate alerts of blocker 5 find a silent failure rate of
  100%. Do not think that the healthcheck covers this.
