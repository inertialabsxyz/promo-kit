"""The console's own FastAPI app — entirely separate from ``promokit.app``.

It serves the static pages and a small JSON API that both the page and the CLI drive. It binds to
loopback only: this tool has no auth and must not be reachable off the machine.

No secret crosses this API. The key lives in ``client.py`` and appears in no response and no
stored record (NFR-6).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from devtool import golden, labels, pairs, runs
from devtool.client import ConsoleClient, console_base_url
from devtool.models import JUDGED_ASSETS, PreferenceLabel, RunRecord, presentation_swapped
from quality.rubrics import COPY_QUALITY

STATIC_DIR = Path(__file__).resolve().parent / "static"

DEFAULT_PORT = 8100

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
_PAGE_OWNERS = {"index.html": "Phase 2a", "compare.html": "Phase 3"}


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


def _pairs_for(run_id: str, other: str | None) -> list[pairs.Pair]:
    try:
        record = runs.load(run_id)
        against = runs.load(other) if other else None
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

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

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
    async def api_config() -> dict[str, Any]:
        return {
            "base_url": console_base_url(),
            "labeller": labeller(),
            "judged_assets": list(JUDGED_ASSETS),
            "platform_limits": PLATFORM_LIMITS,
            "typical_seconds": TYPICAL_SECONDS,
            "asset_timeout_seconds": ASSET_TIMEOUT_SECONDS,
        }

    @app.post("/api/run")
    async def api_run(
        request: RunRequest,
        client: Annotated[ConsoleClient, Depends(get_client)],
    ) -> dict[str, Any]:
        run_id = runs.next_run_id()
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
        runs.save(record)
        return record.to_dict()

    @app.post("/api/regenerate")
    async def api_regenerate(
        request: RegenerateRequest,
        client: Annotated[ConsoleClient, Depends(get_client)],
    ) -> dict[str, Any]:
        run_id = runs.next_run_id()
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
        runs.save(record)
        return record.to_dict()

    @app.get("/api/runs")
    async def api_runs() -> list[dict[str, Any]]:
        return runs.list_summaries()

    @app.get("/api/runs/{run_id}")
    async def api_run_detail(run_id: str) -> dict[str, Any]:
        try:
            return runs.load(run_id).to_dict()
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail=f"no such run: {run_id}") from None

    # The rubric the compare page shows the human. Served rather than copied into the page so it
    # cannot drift from the one the judge is given: an agreement rate between a human answering
    # "which do I like?" and a judge answering the rubric compares two different questions.
    @app.get("/api/rubric")
    async def api_rubric() -> dict[str, str]:
        return {"copy_quality": COPY_QUALITY}

    @app.get("/api/compare/pairs")
    async def api_compare_pairs(run_id: str, other: str | None = None) -> list[dict[str, Any]]:
        already = set(labels.latest_by_comparison())
        return [pair.payload(pair.comparison_id in already) for pair in _pairs_for(run_id, other)]

    @app.post("/api/labels")
    async def api_post_label(request: LabelRequest) -> dict[str, Any]:
        pair = next(
            (
                p
                for p in _pairs_for(request.run_id, request.other)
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
            labeller=labeller(),
            labelled_at=_now(),
        )
        labels.append(label)
        return label.to_dict()

    @app.get("/api/labels")
    async def api_get_labels() -> dict[str, Any]:
        # `latest_by_comparison`, never the raw list: a re-label supersedes rather than appearing
        # twice. Newest first, so the last thing someone did is the first thing they see.
        latest = sorted(
            labels.latest_by_comparison().values(),
            key=lambda label: label.labelled_at,
            reverse=True,
        )
        return {"count": len(latest), "labels": [label.to_dict() for label in latest]}

    return app


def main() -> None:
    port = int(os.environ.get("PROMOKIT_CONSOLE_PORT", str(DEFAULT_PORT)))
    # Loopback, explicitly: the console has no auth and must not be reachable off the machine.
    uvicorn.run(create_console_app(), host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
