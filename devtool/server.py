"""The console's own FastAPI app — entirely separate from ``promokit.app``.

It serves the static pages and a small JSON API that both the page and the CLI drive. By default it
binds to loopback with no login, for one person on their own machine. It may bind wider only once
tester logins are configured (``auth.py``); ``main`` refuses the combination of the two it must
never run in — reachable off the machine and open.

No secret crosses this API. The key lives in ``client.py`` and appears in no response and no
stored record (NFR-6).
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from devtool import auth as console_auth
from devtool import golden, pairs
from devtool import store as console_store
from devtool.client import ConsoleClient, console_base_url
from devtool.models import JUDGED_ASSETS, PreferenceLabel, RunRecord, presentation_swapped
from quality.rubrics import COPY_QUALITY

STATIC_DIR = Path(__file__).resolve().parent / "static"

DEFAULT_PORT = 8100
DEFAULT_HOST = "127.0.0.1"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# Runs one tester may start per UTC day when logins are on. Every run is up to four provider
# completions on someone else's bill, and the login is the only thing in front of it.
DEFAULT_DAILY_RUN_LIMIT = 50

# What a wrong access code costs the caller. Nothing counts attempts across instances, so the
# defence against guessing is a long code (auth.MIN_CODE_CHARS) and a slow answer.
FAILED_LOGIN_DELAY_SECONDS = 1.0

# Reachable without a session: the login itself, and the stylesheet its page needs.
_OPEN_PATHS = frozenset({"/login"})
_OPEN_PREFIXES = ("/static/",)

# The EV-2 limits from requirements §12, published so the page can show a caption's length against
# its limit without hardcoding a number that lives in the service.
PLATFORM_LIMITS: dict[str, dict[str, int]] = {
    "instagram": {"chars": 2200, "hashtags": 30},
    "x": {"chars": 280},
}

# What a call of each shape usually costs, from `docs/latency-baseline.md` (measured 2026-07-31,
# n=4). The console proxies one blocking call and learns nothing until it returns, so its progress
# bar has no real progress to show — these are what it projects against, so the page can say
# "longer than typical" instead of pretending to know how far along a run is.
TYPICAL_SECONDS: dict[str, float] = {
    "kit": 21.0,  # the orchestrator gathers all four, so a kit is paced by social
    "social": 21.0,  # median of the slowest platform, now that platforms run concurrently
    "email": 4.7,
    "landing": 5.9,  # the polished path; the deterministic base path is ~0
    "poster": 0.6,
}

# `Settings.asset_timeout_seconds` — past this the service has already failed the asset soft, so a
# console still waiting is looking at something other than a slow generator. Hardcoded rather than
# imported: the console imports nothing from the service but `promokit.schemas`.
ASSET_TIMEOUT_SECONDS = 45.0

# Which phase owns each page that is not written yet, so hitting the route early explains itself.
_PAGE_OWNERS = {
    "index.html": "Phase 2a",
    "compare.html": "Phase 3",
    "login.html": "the hosted console",
}


class LoginRequest(BaseModel):
    """Body of ``POST /login``."""

    name: str
    code: str


class RunRequest(BaseModel):
    """Body of ``POST /api/run``. ``event``/``options`` are the service's wire shapes verbatim."""

    event: dict[str, Any]
    options: dict[str, Any] = Field(default_factory=dict)
    event_id: str | None = None


class RegenerateRequest(BaseModel):
    """Body of ``POST /api/regenerate``. The steering hint rides in ``options.tweakHint``."""

    asset: str
    event: dict[str, Any]
    options: dict[str, Any] = Field(default_factory=dict)
    event_id: str | None = None


class LabelRequest(BaseModel):
    """Body of ``POST /api/labels``.

    The client answers in **positions**, never in ``a``/``b``: it is shown the pair in an order it
    cannot map back, and mapping it back is the server's job. It names the run (and, for a
    run-vs-run comparison, the other run) so the server can rebuild the pair and fill in both
    candidates verbatim itself — the page never gets to say what it was judging.
    """

    comparison_id: str
    winner_position: Literal["first", "second", "tie"]
    run_id: str
    other: str | None = None
    reason: str = ""


async def get_client() -> AsyncIterator[ConsoleClient]:
    """The seam every later phase tests against — overridden with a fake in tests."""
    client = ConsoleClient()
    try:
        yield client
    finally:
        await client.aclose()


def labeller() -> str:
    return os.environ.get("PROMOKIT_CONSOLE_LABELLER") or os.environ.get("USER") or "unknown"


def _now() -> str:
    """The console supplies the clock; ``models.py`` never reads one."""
    return datetime.now(UTC).isoformat()


def winner_for(position: str, comparison_id: str) -> Literal["a", "b", "tie"]:
    """Map the human's *position* back to a candidate, exactly as ``judge.parse_verdict`` does.

    ``first``/``second`` are positions, not candidates. Undoing the swap here — once, server-side —
    means no caller can forget it. Getting it wrong would invert every swapped label while every
    number downstream still looked authoritative, which is the one defect in this feature that
    would silently corrupt the whole record.
    """
    if position == "tie":
        return "tie"
    return "a" if (position == "first") != presentation_swapped(comparison_id) else "b"


def daily_run_limit() -> int:
    return int(os.environ.get("PROMOKIT_CONSOLE_DAILY_RUN_LIMIT", str(DEFAULT_DAILY_RUN_LIMIT)))


def current_user(request: Request) -> str:
    """Who is acting: the logged-in tester when logins are on, the local labeller otherwise."""
    user: str | None = getattr(request.state, "user", None)
    return user or labeller()


def _start_of_utc_day() -> str:
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


def _pairs_for(store: console_store.Store, run_id: str, other: str | None) -> list[pairs.Pair]:
    try:
        record = store.load_run(run_id)
        against = store.load_run(other) if other else None
    except FileNotFoundError as missing:
        raise HTTPException(status_code=404, detail=f"no such run: {missing}") from None
    return pairs.build_pairs(record, against)


def _page(filename: str) -> Response:
    path = STATIC_DIR / filename
    if not path.is_file():
        return PlainTextResponse(
            f"devtool/static/{filename} is not present yet — {_PAGE_OWNERS[filename]} owns it.",
            status_code=503,
        )
    return FileResponse(path)


def create_console_app() -> FastAPI:
    app = FastAPI(title="promo-kit dev console", version="0.1.0")
    auth = console_auth.from_env()
    store = console_store.from_env()

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    if auth is not None:

        @app.middleware("http")
        async def _require_session(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            path = request.url.path
            if path in _OPEN_PATHS or path.startswith(_OPEN_PREFIXES):
                return await call_next(request)
            user = auth.verify(request.cookies.get(console_auth.SESSION_COOKIE), time.time())
            if user is None:
                # A page is sent to the login; an API call is told plainly, so the page's own
                # fetch can tell an expired session from a failed run.
                if path.startswith("/api/"):
                    return JSONResponse({"detail": "not logged in"}, status_code=401)
                return RedirectResponse("/login", status_code=303)
            request.state.user = user
            return await call_next(request)

        @app.get("/login")
        async def login_page() -> Response:
            return _page("login.html")

        @app.post("/login")
        async def login(request: LoginRequest) -> Response:
            if not auth.check(request.name, request.code):
                await asyncio.sleep(FAILED_LOGIN_DELAY_SECONDS)
                # One answer for an unknown name and a wrong code: which names exist is not
                # something a guesser gets to learn.
                return JSONResponse({"detail": "unknown name or wrong code"}, status_code=401)
            response = Response(status_code=204)
            response.set_cookie(
                console_auth.SESSION_COOKIE,
                auth.issue(request.name, time.time()),
                max_age=console_auth.SESSION_SECONDS,
                httponly=True,
                secure=True,
                samesite="strict",
            )
            return response

        @app.get("/logout")
        async def logout() -> Response:
            response = RedirectResponse("/login", status_code=303)
            response.delete_cookie(console_auth.SESSION_COOKIE)
            return response

    def _admit_run(user: str) -> None:
        # Counts runs started, and the caller draws its run id — which records the start — before
        # it first awaits, so a burst of requests cannot all be admitted ahead of one another.
        if auth is None:
            return
        limit = daily_run_limit()
        if store.runs_since(user, _start_of_utc_day()) >= limit:
            raise HTTPException(
                status_code=429,
                detail=f"daily limit of {limit} runs reached for {user} — it resets at 00:00 UTC",
            )

    def _own_labels(request: Request) -> str | None:
        # With several testers, each judges blind: one tester's label must neither mark a pair as
        # done for another nor be shown to them. Locally there is one labeller and no filter.
        return current_user(request) if auth is not None else None

    @app.get("/")
    async def index() -> Response:
        return _page("index.html")

    @app.get("/compare")
    async def compare() -> Response:
        return _page("compare.html")

    @app.get("/api/golden")
    async def api_golden() -> list[dict[str, Any]]:
        return golden.load_records()

    @app.get("/api/config")
    async def api_config(request: Request) -> dict[str, Any]:
        return {
            "base_url": console_base_url(),
            "labeller": current_user(request),
            "login": auth is not None,
            "judged_assets": list(JUDGED_ASSETS),
            "platform_limits": PLATFORM_LIMITS,
            "typical_seconds": TYPICAL_SECONDS,
            "asset_timeout_seconds": ASSET_TIMEOUT_SECONDS,
        }

    @app.post("/api/run")
    async def api_run(
        request: RunRequest,
        http_request: Request,
        client: Annotated[ConsoleClient, Depends(get_client)],
    ) -> dict[str, Any]:
        user = current_user(http_request)
        _admit_run(user)
        run_id = store.next_run_id(user, _now())
        correlation_id = f"console-{run_id}"
        payload = {"event": request.event, "options": request.options}
        result = await client.promokit(payload, correlation_id)
        record = RunRecord(
            run_id=run_id,
            correlation_id=correlation_id,
            created_at=_now(),
            event_id=request.event_id,
            event=request.event,
            options=request.options,
            asset=None,
            hint=None,
            status_code=result.status_code,
            duration_seconds=result.duration_seconds,
            response=result.body,
        )
        store.save_run(record, user)
        return record.to_dict()

    @app.post("/api/regenerate")
    async def api_regenerate(
        request: RegenerateRequest,
        http_request: Request,
        client: Annotated[ConsoleClient, Depends(get_client)],
    ) -> dict[str, Any]:
        user = current_user(http_request)
        _admit_run(user)
        run_id = store.next_run_id(user, _now())
        correlation_id = f"console-{run_id}"
        payload = {
            "asset": request.asset,
            "event": request.event,
            "options": request.options,
        }
        result = await client.regenerate(payload, correlation_id)
        hint = request.options.get("tweakHint")
        record = RunRecord(
            run_id=run_id,
            correlation_id=correlation_id,
            created_at=_now(),
            event_id=request.event_id,
            event=request.event,
            options=request.options,
            asset=request.asset,
            hint=None if hint is None else str(hint),
            status_code=result.status_code,
            duration_seconds=result.duration_seconds,
            response=result.body,
        )
        store.save_run(record, user)
        return record.to_dict()

    @app.get("/api/runs")
    async def api_runs() -> list[dict[str, Any]]:
        return store.list_runs()

    @app.get("/api/runs/{run_id}")
    async def api_run_detail(run_id: str) -> dict[str, Any]:
        try:
            return store.load_run(run_id).to_dict()
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail=f"no such run: {run_id}") from None

    # The rubric the compare page shows the human. Served rather than copied into the page so it
    # cannot drift from the one the judge is given: an agreement rate between a human answering
    # "which do I like?" and a judge answering the rubric compares two different questions.
    @app.get("/api/rubric")
    async def api_rubric() -> dict[str, str]:
        return {"copy_quality": COPY_QUALITY}

    @app.get("/api/compare/pairs")
    async def api_compare_pairs(
        request: Request, run_id: str, other: str | None = None
    ) -> list[dict[str, Any]]:
        already = set(store.latest_labels(_own_labels(request)))
        return [
            pair.payload(pair.comparison_id in already) for pair in _pairs_for(store, run_id, other)
        ]

    @app.post("/api/labels")
    async def api_post_label(request: LabelRequest, http_request: Request) -> dict[str, Any]:
        pair = next(
            (
                p
                for p in _pairs_for(store, request.run_id, request.other)
                if p.comparison_id == request.comparison_id
            ),
            None,
        )
        if pair is None:
            raise HTTPException(
                status_code=404,
                detail=f"no pair {request.comparison_id} in run {request.run_id}",
            )
        label = PreferenceLabel(
            comparison_id=pair.comparison_id,
            asset=pair.asset,
            event_id=pair.event_id,
            context=pair.context,
            candidate_a=pair.candidate_a,
            candidate_b=pair.candidate_b,
            source_a=pair.source_a,
            source_b=pair.source_b,
            winner=winner_for(request.winner_position, pair.comparison_id),
            reason=request.reason,
            swapped=presentation_swapped(pair.comparison_id),
            labeller=current_user(http_request),
            labelled_at=_now(),
        )
        store.append_label(label)
        return label.to_dict()

    @app.get("/api/labels")
    async def api_get_labels(request: Request) -> dict[str, Any]:
        # The latest per comparison, never the raw list: a re-label supersedes rather than
        # appearing twice. Newest first, so the last thing someone did is the first thing they see.
        latest = sorted(
            store.latest_labels(_own_labels(request)).values(),
            key=lambda label: label.labelled_at,
            reverse=True,
        )
        return {"count": len(latest), "labels": [label.to_dict() for label in latest]}

    # Every label from every tester, in the order written and in the exact bytes
    # `labels.append` writes — so the download can be appended to `devtool/labels/labels.jsonl`,
    # which is where `make eval-agreement` reads the human record from.
    @app.get("/api/labels/export")
    async def api_export_labels() -> Response:
        lines = "".join(label.to_json() + "\n" for label in store.all_labels())
        return PlainTextResponse(
            lines,
            media_type="application/x-ndjson",
            headers={"Content-Disposition": 'attachment; filename="labels.jsonl"'},
        )

    return app


def main() -> None:
    port = int(os.environ.get("PROMOKIT_CONSOLE_PORT", str(DEFAULT_PORT)))
    host = os.environ.get("PROMOKIT_CONSOLE_HOST", DEFAULT_HOST)
    # Loopback unless logins are configured: an open console reachable off the machine would let
    # anyone with the address spend the provider key.
    if host not in LOOPBACK_HOSTS and console_auth.from_env() is None:
        raise SystemExit(
            f"refusing to bind {host}: PROMOKIT_CONSOLE_TESTERS and "
            "PROMOKIT_CONSOLE_SESSION_SECRET must be set before the console listens off loopback"
        )
    uvicorn.run(create_console_app(), host=host, port=port)


if __name__ == "__main__":
    main()
