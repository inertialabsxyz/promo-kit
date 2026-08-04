# promo-kit — deployable container image (NFR-8, architecture §9).
#
# Base: the Playwright Python image on the tag matching the `playwright` version pinned in
# `uv.lock` (1.61.0). Chromium and its system libraries ship *in the image*, so the
# `playwright install chromium` below only resolves an already-present browser revision at build
# time — nothing is ever downloaded at boot.
#
# Python: the base image's 3.12. `pyproject.toml` declares `requires-python = ">=3.11"` and mypy
# targets 3.11, so 3.12 satisfies both; the local `.venv` is 3.14, which no Playwright base ships.
# `UV_PYTHON_DOWNLOADS=never` keeps uv on that interpreter instead of fetching its own, so the
# image's Python version is a property of the base tag and nothing else. CI should pin 3.12 to
# match.
FROM mcr.microsoft.com/playwright/python:v1.61.0-noble

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON=python3.12 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/.venv/bin:${PATH}"

RUN pip install --no-cache-dir uv==0.11.28

WORKDIR /app

# Dependencies first, from the committed lockfile, so a source-only change does not re-resolve.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-editable

COPY src/ ./src/
COPY templates/ ./templates/
RUN uv sync --frozen --no-editable

# Bake the browser in. `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright` comes from the base image, and
# this must run as root because that path is root-owned — hence before the USER switch below.
RUN playwright install chromium

# Both generators' `_template_dir()` fall back to a repo-layout path (`<pkg>/../../../templates/…`)
# that does not exist for the site-packages install above, so the configured paths are set
# explicitly here (checklist blocker 1). Absolute, so they resolve regardless of working directory.
ENV PROMOKIT_POSTER_TEMPLATE_DIR=/app/templates/poster \
    PROMOKIT_EMAIL_TEMPLATE_DIR=/app/templates/email

# Chromium under root in a container is a needless privilege; `pwuser` is the base image's
# unprivileged account. Everything under /app is read-only to it, which is all the service needs.
USER pwuser

EXPOSE 8000

# `GET /health` is deliberately unauthenticated (auth.py) and returns {"status":"ok"}, so it is the
# readiness/liveness target. Probed with the stdlib rather than curl so the check depends on
# nothing beyond the Python that is already required to serve the request.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import json,urllib.request;assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=4))['status']=='ok'"]

CMD ["uvicorn", "promokit.app:app", "--host", "0.0.0.0", "--port", "8000"]
