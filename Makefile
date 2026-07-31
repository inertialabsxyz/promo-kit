.PHONY: check lint typecheck test test-unit test-integration test-eval fix install \
	docker-build docker-run

IMAGE ?= promo-kit:local
CONTAINER ?= promo-kit
PORT ?= 8000
# Chromium is ~300MB resident per concurrent render (architecture §9) and
# `Settings.max_concurrent_renders` defaults to 2, so ~600MB of browser plus the Python/uvicorn
# baseline and headroom. Revisit against Phase 2b's measured peak RSS — see docs/deployment.md.
MEMORY ?= 1g

# CI gate: must pass before every commit.
check: lint typecheck test

lint:
	uv run ruff format --check .
	uv run ruff check .

typecheck:
	uv run mypy src/promokit

# All tests except the slow, full-pipeline evals.
test:
	uv run pytest tests/unit tests/integration

test-unit:
	uv run pytest tests/unit

test-integration:
	uv run pytest tests/integration

# Pre-PR gate: Layer 1 deterministic contract evals over the golden set (requirements §12).
test-eval:
	uv run pytest tests/eval

fix:
	uv run ruff format .
	uv run ruff check --fix .

# One-time local setup: dev tooling + the Playwright Chromium runtime for poster rendering.
install:
	uv sync --extra dev
	uv run playwright install chromium

# The deployable artifact (NFR-8, architecture §9) — see docs/deployment.md.
docker-build:
	docker build -t $(IMAGE) .

# Detached so the image can be exercised (health, /promokit) the same way by a human and by CI.
# Secrets are passed through from the caller's environment, never baked in and never a mounted
# .env; `docker logs $(CONTAINER)` and `docker stop $(CONTAINER)` drive it from there.
# `--ipc=host` is Playwright's documented requirement for Chromium: the default IPC namespace caps
# /dev/shm at 64MB, well under what a 1080x1350 render needs, and Chromium crashes rather than
# degrading — a poster that fails soft for a reason that is pure container configuration.
docker-run:
	docker run --rm --detach --name $(CONTAINER) \
		--ipc=host \
		--memory=$(MEMORY) \
		--publish $(PORT):8000 \
		--env PROMOKIT_API_KEY \
		--env PROMOKIT_ANTHROPIC_API_KEY \
		$(IMAGE)
