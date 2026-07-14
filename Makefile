.PHONY: check lint typecheck test test-unit test-integration test-eval fix install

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
