.PHONY: check lint typecheck test test-unit test-integration test-eval fix install

# CI gate: must pass before every commit.
check: lint typecheck test

lint:
	ruff format --check .
	ruff check .

typecheck:
	mypy src/promokit

# All tests except the slow, full-pipeline evals.
test:
	pytest tests/unit tests/integration

test-unit:
	pytest tests/unit

test-integration:
	pytest tests/integration

# Pre-PR gate: Layer 1 deterministic contract evals over the golden set (requirements §12).
test-eval:
	pytest tests/eval

fix:
	ruff format .
	ruff check --fix .

# One-time local setup: dev tooling + the Playwright Chromium runtime for poster rendering.
install:
	pip install -e ".[dev]"
	playwright install chromium
