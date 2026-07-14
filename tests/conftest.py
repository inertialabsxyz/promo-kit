"""Shared test fixtures.

The app is built with a stub provider and a known API key injected via FastAPI's
``dependency_overrides``, so tests run offline with no real LLM. In Phase 1 every generator is a
stub that raises before any LLM call, so ``StubLLMProvider`` is sufficient everywhere here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from promokit.app import create_app, get_provider
from promokit.config import Settings, get_settings
from promokit.providers import StubLLMProvider

TEST_API_KEY = "test-key"
GOLDEN_PATH = Path(__file__).parent / "eval" / "golden" / "events.json"


@pytest.fixture
def settings() -> Settings:
    return Settings(api_key=TEST_API_KEY, provider="stub")


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    application = create_app()
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[get_provider] = lambda: StubLLMProvider()
    return application


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_API_KEY}"}


@pytest.fixture(scope="session")
def golden_events() -> list[dict[str, Any]]:
    """The frozen golden set (requirements §12) as a list of ``{id, event}`` records."""
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
