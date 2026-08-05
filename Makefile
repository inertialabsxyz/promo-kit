.PHONY: check lint typecheck test test-unit test-integration test-eval test-quality \
	eval-baseline eval-calibrate eval-agreement fix install docker-build docker-run \
	console console-run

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
	uv run mypy src/promokit tests/quality devtool

# All tests except the slow, full-pipeline evals.
test:
	uv run pytest tests/unit tests/integration tests/devtool

test-unit:
	uv run pytest tests/unit

test-integration:
	uv run pytest tests/integration

# Pre-PR gate: Layer 1 deterministic contract evals over the golden set (requirements §12).
test-eval:
	uv run pytest tests/eval

# Layer 2 quality evals (requirements §12): EV-10 copy quality, EV-11 regeneration steering.
#
# LIVE AND BILLED, and deliberately not part of any other target. A cassette key is a hash of the
# prompt, so a prompt change misses every cassette — and the judge's job is to read output no
# cassette contains. This layer therefore cannot run offline, which is why it is neither in
# `check` nor in `test-eval`. Run it by hand before shipping a prompt, generator or model change.
#
# `-s` because the run's value is the report it prints, not the boolean.
test-quality:
	PROMOKIT_QUALITY=1 uv run pytest tests/quality -s

# Capture the accepted baseline for `test-quality` to compare against. FREE AND OFFLINE — it
# replays the committed Layer 1 cassettes, which already record the accepted prompts' output.
# Capture it BEFORE re-recording cassettes for a prompt change: once they hold the new output,
# replay yields the thing under test and the gate compares it to itself. `--live` regenerates
# against the real provider instead (billed; only needed if cassettes are stale).
# Run as a module so `tests/` is on the path and the root conftest resolves (running the file
# directly puts tests/quality/ first, which shadows it with the Layer 2 conftest).
eval-baseline:
	PYTHONPATH=src:tests uv run python -m quality.make_baseline $(EVENTS)

# Prove the judge before trusting it (requirements §12). Two controls: it must tie on
# identical text, and must prefer the real copy over deliberately rubric-violating filler.
# LIVE AND BILLED, but tiny — two judge calls per event, no generation.
eval-calibrate:
	PYTHONPATH=src:tests uv run python -m quality.calibrate $(EVENTS)

# Report how often the Layer 2 judge agrees with the human labels recorded by the console
# (`devtool/labels/labels.jsonl`). The human half of the calibration requirements §12 asks for.
# LIVE AND BILLED, but tiny — one judge call per label, no generation. It gates no merge; the
# report a human reads is the point. Implemented in Phase 3 (a stub until then).
eval-agreement:
	PYTHONPATH=src:tests uv run python -m quality.agreement $(ARGS)

# The dev console (prompts/devtool/README.md): drives this repo's HTTP API by hand. Foreground,
# bound to 127.0.0.1 — it has no auth of its own. `PROMOKIT_CONSOLE_BASE_URL` picks the service to
# drive, `PROMOKIT_API_KEY` is presented to it. `tests` is on the path for the quality harness the
# console's contracts delegate to.
console:
	PYTHONPATH=src:tests uv run python -m devtool.server

# The console's batch driver — sweep the golden set without the UI.
# Implemented in Phase 2b (raises NotImplementedError until then).
console-run:
	PYTHONPATH=src:tests uv run python -m devtool.cli $(ARGS)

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
