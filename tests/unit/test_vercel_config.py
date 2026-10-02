"""Unit tests for vercel.json — the Vercel deployment's routing (docs/deployment.md)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi.routing import APIRoute

from promokit.app import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]

# FastAPI's unauthenticated schema routes. Schema only, but blocked for an internet-facing
# deployment (deployment.md "Route exposure").
SCHEMA_PATHS = ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json")


def _config() -> dict[str, Any]:
    config: dict[str, Any] = json.loads((REPO_ROOT / "vercel.json").read_text())
    return config


def _service_for(path: str) -> str | None:
    # A service is internal unless a rewrite names it, so an unmatched path never reaches a
    # container — Vercel answers it with its own 404. Rewrites are tried in order and the first
    # match is final, so the first match is the answer.
    for rule in _config()["rewrites"]:
        if re.fullmatch(rule["source"], path):
            service: str = rule["destination"]["service"]
            return service
    return None


def _routed(path: str) -> bool:
    return _service_for(path) == "api"


def test_container_service_builds_from_the_repo_dockerfile() -> None:
    services = _config()["services"]
    # `console` is the hosted dev console (tests/devtool/test_vercel_console.py); nothing else.
    assert set(services) == {"api", "console"}
    service = services["api"]
    assert service["runtime"] == "container"
    # The one Dockerfile CI builds and serves — not a second one that could drift from it.
    dockerfile = (REPO_ROOT / service["root"] / service["entrypoint"]).resolve()
    assert dockerfile == REPO_ROOT / "Dockerfile"
    assert dockerfile.is_file()


def test_schema_routes_are_not_routed_to_any_service() -> None:
    # Both services are FastAPI apps and both serve these; neither is reachable through Vercel.
    for path in SCHEMA_PATHS:
        assert _service_for(path) is None, path


def test_every_api_route_is_routed_to_the_service() -> None:
    # Guards the other direction: a future route whose path happens to start with an excluded
    # prefix would be silently unreachable on Vercel.
    paths = {route.path for route in create_app().routes if isinstance(route, APIRoute)}
    assert {"/health", "/promokit", "/promokit/regenerate"} <= paths
    for path in paths:
        assert _routed(path), path
