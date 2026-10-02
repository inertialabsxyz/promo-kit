# The hosted dev console (devtool/) — a second image, deployed beside the service's own.
#
# Named `Containerfile` because Vercel builds a container service from a file called `Dockerfile`
# or `Containerfile` with that file's directory as the context; this image needs the repo root as
# its context, and `Dockerfile` there is the service's. Locally: `docker build -f Containerfile .`
#
# It is not the product and nothing here goes into the `Dockerfile` image: the console drives
# promo-kit over its HTTP API like any other host. It needs no browser, so the base is plain
# Python on the same 3.12 the service image and CI run.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/.venv/bin:${PATH}"

RUN pip install --no-cache-dir uv==0.11.28

WORKDIR /app

# Dependencies first, from the committed lockfile. The `console` extra is the Postgres driver —
# the only dependency the console has that the service does not.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-editable --extra console

# The console compiles against `promokit.schemas`, and the Layer 2 harness it shares its
# renderers with imports the generators — so the package is installed, though never served.
COPY src/ ./src/
RUN uv sync --frozen --no-editable --extra console

# The console itself, the harness it delegates to (`quality.*`, with the accepted baseline the
# compare page judges against), and the golden set its presets come from.
COPY devtool/ ./devtool/
COPY tests/quality/ ./tests/quality/
COPY tests/eval/golden/ ./tests/eval/golden/

# `devtool` imports from the repo root and `quality` from `tests/`, exactly as `make console` runs
# it. The console listens off loopback here, which `devtool.server.main` allows only once tester
# logins are configured — without them the container exits rather than serve an open console.
ENV PYTHONPATH=/app:/app/tests \
    PROMOKIT_CONSOLE_HOST=0.0.0.0

RUN useradd --create-home --uid 1000 console
USER console

EXPOSE 8000

# The platform names the port (`PORT`) and, when a managed database is attached, its URL
# (`DATABASE_URL`). With no database the console still works on a SQLite file in /tmp — runs and
# labels then last only as long as the instance, which is right for a preview and wrong for
# anything whose labels matter.
CMD ["sh", "-c", "PROMOKIT_CONSOLE_PORT=${PORT:-8000} PROMOKIT_CONSOLE_DATABASE_URL=${PROMOKIT_CONSOLE_DATABASE_URL:-${DATABASE_URL:-sqlite:////tmp/console.db}} exec python -m devtool.server"]
