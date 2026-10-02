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


def _routed(path: str) -> bool:
    # A service is internal unless a rewrite names it, so an unmatched path never reaches the
    # container — Vercel answers it with its own 404. Only rewrites whose destination is the
    # container service count: one pointing anywhere else does not reach the API.
    return any(
        rule["destination"] == {"service": "api"} and re.fullmatch(rule["source"], path)
        for rule in _config()["rewrites"]
    )


def test_container_service_builds_from_the_repo_dockerfile() -> None:
    services = _config()["services"]
    assert set(services) == {"api"}
    service = services["api"]
    assert service["runtime"] == "container"
    # The one Dockerfile CI builds and serves — not a second one that could drift from it.
    dockerfile = (REPO_ROOT / service["root"] / service["entrypoint"]).resolve()
    assert dockerfile == REPO_ROOT / "Dockerfile"
    assert dockerfile.is_file()


def test_schema_routes_are_not_routed_to_the_service() -> None:
    for path in SCHEMA_PATHS:
        assert not _routed(path), path


def test_every_api_route_is_routed_to_the_service() -> None:
    # Guards the other direction: a future route whose path happens to start with an excluded
    # prefix would be silently unreachable on Vercel.
    paths = {route.path for route in create_app().routes if isinstance(route, APIRoute)}
    assert {"/health", "/promokit", "/promokit/regenerate"} <= paths
    for path in paths:
        assert _routed(path), path
