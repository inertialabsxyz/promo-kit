"""The hosted console's place in ``vercel.json`` — the second service beside the API.

The two services share one hostname, so what matters is that neither can shadow the other: every
console route reaches the console, every API route still reaches the API, and the console finds
the API through a private binding rather than a hardcoded address.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from devtool import server

REPO_ROOT = Path(__file__).resolve().parents[2]

# Served by FastAPI on both services and deliberately unrouted (docs/deployment.md).
SCHEMA_PATHS = {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}

# The service's public surface (architecture §5). Listed rather than imported: the console may
# not import `promokit.app` (test_boundary.py), and these three paths are the wire contract.
API_PATHS = ("/health", "/promokit", "/promokit/regenerate")


def _config() -> dict[str, Any]:
    config: dict[str, Any] = json.loads((REPO_ROOT / "vercel.json").read_text())
    return config


def _service_for(path: str) -> str | None:
    for rule in _config()["rewrites"]:
        if re.fullmatch(rule["source"], path):
            service: str = rule["destination"]["service"]
            return service
    return None


@pytest.fixture
def hosted_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """Every path the console serves once logins are on — the hosted route table."""
    monkeypatch.setenv("PROMOKIT_CONSOLE_TESTERS", "ana:ana-access-code-0001")
    monkeypatch.setenv("PROMOKIT_CONSOLE_SESSION_SECRET", "s" * 40)
    monkeypatch.setenv("PROMOKIT_CONSOLE_DATABASE_URL", f"sqlite:///{tmp_path / 'c.db'}")
    app = server.create_console_app()
    paths = {route.path for route in app.routes if isinstance(route, APIRoute)}
    return paths - SCHEMA_PATHS


def test_the_console_builds_from_its_own_dockerfile() -> None:
    service = _config()["services"]["console"]
    assert service["runtime"] == "container"
    # Vercel builds with the file's own directory as the context and accepts only the names
    # `Dockerfile` and `Containerfile`. The image needs `src/` and `tests/quality/` as well as
    # `devtool/`, so the file has to sit at the repo root — and `Dockerfile` there is the API's.
    assert service["root"] == "."
    dockerfile = (REPO_ROOT / service["root"] / service["entrypoint"]).resolve()
    assert dockerfile == REPO_ROOT / "Containerfile"
    assert dockerfile.is_file()


def test_the_console_reaches_the_api_through_a_private_binding() -> None:
    # The variable `devtool.client` reads its target from, filled in per deployment — so a preview
    # console drives its own preview API, and nothing names a hostname.
    assert _config()["services"]["console"]["bindings"] == [
        {"type": "service", "service": "api", "format": "url", "env": "PROMOKIT_CONSOLE_BASE_URL"}
    ]


def test_every_console_route_is_routed_to_the_console(hosted_paths: set[str]) -> None:
    assert {"/", "/compare", "/login", "/logout", "/api/run", "/api/labels/export"} <= hosted_paths
    for path in hosted_paths:
        assert _service_for(path.replace("{run_id}", "r-0001")) == "console", path


def test_the_console_static_files_are_routed_to_the_console() -> None:
    for name in ("styles.css", "app.js", "compare.js", "login.js"):
        assert (server.STATIC_DIR / name).is_file()
        assert _service_for(f"/static/{name}") == "console"


def test_the_token_file_and_the_font_are_routed_to_the_console() -> None:
    # The Harbour files are in a subdirectory of `static/`. The hosted console must serve them,
    # or the pages have no colours and no font.
    for name in ("harbour/tokens.css", "harbour/fonts/inter-latin-wght-normal.woff2"):
        assert (server.STATIC_DIR / name).is_file()
        assert _service_for(f"/static/{name}") == "console"


def test_the_console_does_not_shadow_the_api() -> None:
    for path in API_PATHS:
        assert _service_for(path) == "api", path


def test_schema_routes_reach_neither_service() -> None:
    for path in SCHEMA_PATHS:
        assert _service_for(path) is None, path
