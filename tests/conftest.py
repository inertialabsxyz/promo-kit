"""Shared test fixtures.

The app is built with a stub provider and a known API key injected via FastAPI's
``dependency_overrides``, so tests run offline with no real LLM. ``StubLLMProvider`` is enough
wherever LLM *content* is irrelevant (contract shape, auth, fail-soft).

Cross-asset tests that need one provider to serve a whole kit use ``KitCassetteProvider``: each
generator owns its own ``tests/eval/cassettes/<asset>/`` subdir, so a single-directory
``CassetteLLMProvider`` cannot cover a fan-out run. Cassette keys are content hashes of the full
request, so searching every subdir is unambiguous.
"""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from promokit import browser
from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.providers import CassetteLLMProvider, StubLLMProvider
from promokit.providers.cassette import record_enabled
from promokit.providers.llm import Completion, JSONSchema, LLMProvider

# The dev console lives at the repo root, not under `src/`, so it stays out of the wheel — which
# means `pythonpath = ["src", "tests"]` does not reach it. It is put on the path here rather than
# in `tests/devtool/conftest.py` because a second file named `conftest` shadows this one for the
# suites that import fixtures from it by name. Without the root on the path, `tests/devtool/` is
# itself importable as a namespace package called `devtool` and shadows the real package.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

TEST_API_KEY = "test-key"
GOLDEN_PATH = Path(__file__).parent / "eval" / "golden" / "events.json"
CASSETTE_ROOT = Path(__file__).parent / "eval" / "cassettes"

# Distinctive opening phrases of each generator's system prompt, used to route a *recording* into
# the right asset subdir (issue #6). A whole-kit run drives several generators through one
# provider, so the recorder cannot infer the asset from the fixture it was built for.
_ASSET_PROMPT_MARKERS: tuple[tuple[str, str], ...] = (
    ("announcement emails", "email"),
    ("social media copywriter", "social"),
)


def asset_for_system_prompt(system: str) -> str | None:
    """The asset a system prompt belongs to, or ``None`` when no marker matches."""
    for marker, asset in _ASSET_PROMPT_MARKERS:
        if marker in system:
            return asset
    return None


class KitCassetteProvider:
    """Cassette provider for whole-kit runs: one provider spanning every per-asset subdir.

    On **replay** (the default, and the only mode ``make check``/``make test-eval`` use) it is
    never given a real provider, so it cannot reach the network: it resolves a request against
    every subdir in turn, and a request with no cassette anywhere raises ``FileNotFoundError`` —
    the intended prompt-drift signal (requirements §12), never a silent fallback.

    On **record** it routes each request to the subdir of the generator that issued it, resolved
    from a marker in the system prompt, falling back to ``record_fallback_asset``. Without that,
    a fan-out recording pass writes every generator's cassette into one directory (issue #6).
    """

    def __init__(
        self,
        root: Path,
        model: str,
        temperature: float,
        real_provider: LLMProvider | None = None,
        record_fallback_asset: str = "social",
    ) -> None:
        self._root = Path(root)
        self._model = model
        self._temperature = temperature
        self._real = real_provider
        self._record_fallback_asset = record_fallback_asset
        self._providers = [
            CassetteLLMProvider(cassette_dir=path, model=model, temperature=temperature)
            for path in sorted(self._root.iterdir())
            if path.is_dir()
        ]

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        if record_enabled():
            return await self._recorder_for(system).complete(system, user)
        for provider in self._providers:
            try:
                return await provider.complete(system, user)
            except FileNotFoundError:
                continue
        raise FileNotFoundError(
            f"No cassette for this request under any asset subdir of {self._root}. "
            "The prompt likely changed — re-record with PROMOKIT_RECORD=1."
        )

    def _recorder_for(self, system: str) -> CassetteLLMProvider:
        asset = asset_for_system_prompt(system) or self._record_fallback_asset
        return CassetteLLMProvider(
            cassette_dir=self._root / asset,
            model=self._model,
            temperature=self._temperature,
            real_provider=self._real,
        )


# The assets whose base path calls the LLM — a whole-kit replay needs a cassette for each of them
# (poster is pure templating; landing's polish is opt-in and degrades to the deterministic path).
LLM_BACKED_ASSETS = ("social", "email")


def cassettes_recorded() -> bool:
    """True when every LLM-backed asset has recorded cassettes, so a whole kit can be replayed.

    A partial recording (one asset only) cannot serve a fan-out run, so it must still skip rather
    than fail: ``make check`` has to stay green offline.
    """
    return all(any((CASSETTE_ROOT / asset).glob("*.json")) for asset in LLM_BACKED_ASSETS)


@pytest.fixture
def settings() -> Settings:
    return Settings(api_key=SecretStr(TEST_API_KEY), provider="stub")


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    application = create_app()
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[get_provider] = lambda: StubLLMProvider()
    return application


@pytest_asyncio.fixture(autouse=True)
async def close_shared_browser() -> AsyncIterator[None]:
    """Close the process-wide render browser after every async test.

    `render_poster` starts one lazily when no lifespan has run (a direct call, the EV-5 eval), and
    a browser is tied to the loop that launched it — so without this each test would leave a
    Chromium behind and the suite would end up running dozens at once. Tests driving the app
    through `TestClient` are covered instead by entering the client, which runs the lifespan.
    """
    yield
    await browser.stop_browser()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # Entered, not just constructed: that runs the app's lifespan, so the shared browser is
    # started and — the part that matters for the suite — stopped exactly once per client.
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_API_KEY}"}


@pytest.fixture(scope="session")
def golden_events() -> list[dict[str, Any]]:
    """The frozen golden set (requirements §12) as a list of ``{id, event}`` records."""
    records: list[dict[str, Any]] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    return records


@pytest.fixture
def kit_cassette_provider() -> KitCassetteProvider:
    """One replay provider covering every asset's cassettes — for cross-asset (whole-kit) runs."""
    config = Settings()
    return KitCassetteProvider(
        root=CASSETTE_ROOT, model=config.model, temperature=config.temperature
    )
