"""Batch driver for the console — sweep the golden set from a terminal.

Invoked by ``make console-run ARGS="..."`` as ``python -m devtool.cli``; the signature below is
what that target depends on and does not change.

Three subcommands: ``run`` (a full kit), ``regen`` (one asset, optionally steered) and ``show``
(read the run store, no network). Everything it does goes through the documented HTTP API via
``devtool.client`` — the console never reaches into the service (README §3).

The exit code is the point: ``0`` only when every asset of every run came back ``"ok"``, so the
command drops into a shell loop or a pre-flight check unchanged. A failure always prints why.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, Protocol, TextIO

import httpx

from devtool import golden, runs
from devtool.client import ConsoleClient, ConsoleResponse, console_base_url
from devtool.models import ASSETS, RunRecord

# Same bound, for the same reason, as `tests/quality/generate.py`'s MAX_CONCURRENT_EVENTS: the
# service allows 60 requests per minute per key (`Settings.rate_limit_per_minute`), so a sweep
# that fans out wider turns itself into a retry storm instead of finishing sooner.
DEFAULT_CONCURRENCY = 4

_SELECTORS = ("--event-id", "--all", "--file")


class UsageError(Exception):
    """A bad invocation. Reported as a message on stderr and exit 1 — never a traceback."""


class Client(Protocol):
    """The slice of ``ConsoleClient`` this module drives; tests substitute a fake."""

    async def promokit(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse: ...

    async def regenerate(self, payload: dict[str, Any], correlation_id: str) -> ConsoleResponse: ...

    async def aclose(self) -> None: ...


def build_client() -> Client:
    """The seam tests replace. The real client reads the API key; nothing else ever sees it."""
    return ConsoleClient()


@dataclass(frozen=True)
class Target:
    """One event to send: the golden id it came from (if any) and the wire payloads verbatim."""

    event_id: str | None
    event: dict[str, Any]
    options: dict[str, Any]

    @property
    def label(self) -> str:
        return self.event_id or "(ad-hoc)"


# --- Argument parsing -------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    """An ``ArgumentParser`` whose errors are exit 1 with a message, not exit 2 with a usage dump.

    A usage error and a failed run are the same thing to a caller in a shell loop: something to
    fix. Both exit 1.
    """

    def error(self, message: str) -> NoReturn:
        raise UsageError(f"{self.prog}: error: {message}")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="devtool.cli",
        description="Drive the promo-kit HTTP API from a terminal.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    run = subcommands.add_parser("run", help="generate a full kit")
    _add_selectors(run, with_all=True)
    run.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        help=f"in-flight requests during --all (default {DEFAULT_CONCURRENCY})",
    )
    _add_json(run)

    regen = subcommands.add_parser("regen", help="re-roll a single asset")
    _add_selectors(regen, with_all=False)
    regen.add_argument("--asset", choices=ASSETS, required=True, help="the asset to re-roll")
    regen.add_argument("--hint", default=None, help="steering hint (FR-7)")
    _add_json(regen)

    show = subcommands.add_parser("show", help="read the run store; no network")
    show.add_argument("run_id", nargs="?", help="print one stored run as JSON")
    show.add_argument(
        "--list", action="store_true", dest="list_runs", help="list runs, newest first"
    )
    _add_json(show)

    return parser


def _add_selectors(parser: argparse.ArgumentParser, *, with_all: bool) -> None:
    parser.add_argument("--event-id", default=None, help="one golden-set event")
    if with_all:
        parser.add_argument("--all", action="store_true", help="every golden-set event")
    parser.add_argument("--file", default=None, help="an ad-hoc event: EventIn or {event, options}")


def _add_json(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print JSON to stdout and nothing else, so the command composes with jq",
    )


# --- Targets ----------------------------------------------------------------------------------


def resolve_targets(args: argparse.Namespace) -> list[Target]:
    """The events to send, in golden-set order. Exactly one selector must be given."""
    event_id: str | None = args.event_id
    sweep: bool = getattr(args, "all", False)
    file_path: str | None = args.file

    chosen = [
        name for name, given in zip(_SELECTORS, (event_id, sweep, file_path), strict=True) if given
    ]
    if len(chosen) != 1:
        given = f"got {', '.join(chosen)}" if chosen else "got none"
        raise UsageError(f"exactly one of {', '.join(_SELECTORS)} is required ({given})")

    if sweep:
        return [target_from_record(record) for record in golden.load_records()]
    if event_id is not None:
        try:
            return [target_from_record(golden.record_for(event_id))]
        except KeyError:
            raise UsageError(f"no such golden event: {event_id}") from None
    return [load_file_target(Path(str(file_path)))]


def target_from_record(record: dict[str, Any]) -> Target:
    return Target(
        event_id=record.get("id"),
        event=record["event"],
        options=record.get("options") or {},
    )


def load_file_target(path: Path) -> Target:
    """An ad-hoc event from a file: either a bare ``EventIn`` or a full ``{event, options}``."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise UsageError(f"cannot read {path}: {exc}") from None
    except json.JSONDecodeError as exc:
        raise UsageError(f"{path} is not valid JSON: {exc}") from None
    if not isinstance(raw, dict):
        raise UsageError(f"{path} must contain a JSON object")
    if isinstance(raw.get("event"), dict):
        return target_from_record(raw)
    return Target(event_id=None, event=raw, options={})


# --- Driving the API --------------------------------------------------------------------------


def reserve_run_ids(count: int) -> list[str]:
    """Ids assigned in golden-set order up front, before anything is dispatched.

    A sweep saves concurrently, so ids cannot be derived from the store per record without two
    tasks claiming the same number; reserving in order also keeps a run id tied to its position.
    """
    first = int(runs.next_run_id().removeprefix("r-"))
    return [f"r-{first + offset:04d}" for offset in range(count)]


async def execute(
    targets: Sequence[Target],
    client: Client,
    *,
    asset: str | None = None,
    hint: str | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> list[RunRecord]:
    """Send every target, store each result, and return the records in target order."""
    run_ids = reserve_run_ids(len(targets))
    semaphore = asyncio.Semaphore(concurrency)

    async def drive(target: Target, run_id: str) -> RunRecord:
        async with semaphore:
            correlation_id = f"console-{run_id}"
            options = dict(target.options)
            if hint is not None:
                options["tweakHint"] = hint
            payload: dict[str, Any] = {"event": target.event, "options": options}
            if asset is None:
                result = await client.promokit(payload, correlation_id)
            else:
                result = await client.regenerate({"asset": asset, **payload}, correlation_id)
            record = RunRecord(
                run_id=run_id,
                correlation_id=correlation_id,
                created_at=datetime.now(UTC).isoformat(),
                event_id=target.event_id,
                event=target.event,
                options=options,
                asset=asset,
                hint=hint,
                status_code=result.status_code,
                duration_seconds=result.duration_seconds,
                response=result.body if isinstance(result.body, dict) else {"body": result.body},
            )
            runs.save(record)
            return record

    # `gather` returns in submission order, so the report is in golden-set order whatever order
    # the service answers in: concurrency is an optimisation and must not leak into the output.
    return list(
        await asyncio.gather(
            *(drive(target, run_id) for target, run_id in zip(targets, run_ids, strict=True))
        )
    )


async def _drive_targets(
    targets: Sequence[Target],
    *,
    asset: str | None,
    hint: str | None,
    concurrency: int,
) -> list[RunRecord]:
    client = build_client()
    try:
        return await execute(targets, client, asset=asset, hint=hint, concurrency=concurrency)
    finally:
        await client.aclose()


# --- Reporting --------------------------------------------------------------------------------


def asset_statuses(record: RunRecord) -> dict[str, str]:
    """Per-asset ``status`` from the response, or ``{}`` when the request itself failed."""
    if not _is_success(record.status_code):
        return {}
    if record.asset is not None:
        return {record.asset: str(record.response.get("status", "error"))}
    assets = record.response.get("assets")
    if not isinstance(assets, dict):
        return {}
    return {
        name: str(assets[name].get("status", "error"))
        if isinstance(assets.get(name), dict)
        else "error"
        for name in ASSETS
    }


def summary_rows(records: Sequence[RunRecord]) -> list[str]:
    """One row per run: event, per-asset status, duration, run id."""
    width = max((len(record_label(record)) for record in records), default=0)
    return [
        "  ".join(
            (
                record_label(record).ljust(width),
                _status_cell(record),
                f"{record.duration_seconds:7.1f}s",
                record.run_id,
            )
        )
        for record in records
    ]


def failure_lines(record: RunRecord) -> list[str]:
    """Why a run failed. A bare exit code is not a diagnosis."""
    label = record_label(record)
    if not _is_success(record.status_code):
        # The service's 400 is the structured {error, details} envelope, and the details are the
        # useful part — print the body, not just the code.
        body = json.dumps(record.response, indent=2, ensure_ascii=False)
        return [f"{record.run_id} {label}: HTTP {record.status_code}", body]
    return [
        f"{record.run_id} {label}: {name} returned error — {_message_for(record, name)}"
        for name, status in asset_statuses(record).items()
        if status != "ok"
    ]


def summary_table(summaries: Sequence[dict[str, Any]]) -> list[str]:
    """``show --list`` — the stored runs, newest first."""
    if not summaries:
        return ["no runs recorded yet"]
    return [
        "  ".join(
            (
                str(summary["run_id"]),
                str(summary["created_at"]),
                str(summary["event_id"] or "(ad-hoc)"),
                str(summary["asset"] or "kit"),
                f"HTTP {summary['status_code']}",
                f"{float(summary['duration_seconds']):.1f}s",
            )
        )
        for summary in summaries
    ]


def exit_code(records: Sequence[RunRecord]) -> int:
    """0 only when every request was 2xx and every asset came back ``"ok"``."""
    for record in records:
        if not _is_success(record.status_code):
            return 1
        if any(status != "ok" for status in asset_statuses(record).values()):
            return 1
    return 0


def record_label(record: RunRecord) -> str:
    return record.event_id or "(ad-hoc)"


def _is_success(status_code: int) -> bool:
    return 200 <= status_code < 300


def _status_cell(record: RunRecord) -> str:
    statuses = asset_statuses(record)
    if not statuses:
        return f"HTTP {record.status_code}"
    return " ".join(f"{name}:{status}" for name, status in statuses.items())


def _message_for(record: RunRecord, name: str) -> str:
    asset: Any
    if record.asset is not None:
        asset = record.response
    else:
        # `asset_statuses` reports a missing asset as an error, so this lookup must tolerate one:
        # a slot the contract says is there but isn't is a diagnosis to print, not a traceback.
        assets = record.response.get("assets")
        asset = assets.get(name) if isinstance(assets, dict) else None
    message = asset.get("message") if isinstance(asset, dict) else None
    return str(message) if message else "no message"


def tally(records: Sequence[RunRecord]) -> str:
    """The closing count: how many assets came back ``"error"``, and any failed requests."""
    statuses = [status for record in records for status in asset_statuses(record).values()]
    errored = sum(1 for status in statuses if status != "ok")
    counted = f'{errored} of {len(statuses)} assets returned "error"'
    failed = sum(1 for record in records if not _is_success(record.status_code))
    if failed:
        counted += f"; {failed} request(s) returned a non-2xx status"
    return counted


def _emit(lines: Sequence[str], stream: TextIO) -> None:
    for line in lines:
        print(line, file=stream)


def report(records: Sequence[RunRecord], *, as_json: bool) -> int:
    """Print the run report and return the process exit code."""
    # In --json mode stdout carries the JSON array and nothing else, so every human-readable line
    # moves to stderr and the command still composes with jq.
    human = sys.stderr if as_json else sys.stdout
    _emit(summary_rows(records), human)
    for record in records:
        _emit(failure_lines(record), human)
    print(tally(records), file=human)
    if as_json:
        json.dump([record.to_dict() for record in records], sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    return exit_code(records)


# --- Subcommands ------------------------------------------------------------------------------


def _run(args: argparse.Namespace, *, asset: str | None) -> int:
    targets = resolve_targets(args)
    concurrency = int(getattr(args, "concurrency", 1))
    if concurrency < 1:
        raise UsageError("--concurrency must be at least 1")
    hint: str | None = getattr(args, "hint", None)
    try:
        records = asyncio.run(
            _drive_targets(targets, asset=asset, hint=hint, concurrency=concurrency)
        )
    except httpx.HTTPError as exc:
        raise UsageError(f"cannot reach {console_base_url()}: {exc}") from None
    return report(records, as_json=bool(args.as_json))


def _show(args: argparse.Namespace) -> int:
    run_id: str | None = args.run_id
    if bool(args.list_runs) == (run_id is not None):
        raise UsageError("show takes either --list or one run id")

    if run_id is None:
        summaries = runs.list_summaries()
        if args.as_json:
            json.dump(summaries, sys.stdout, ensure_ascii=False)
            sys.stdout.write("\n")
        else:
            _emit(summary_table(summaries), sys.stdout)
        return 0

    try:
        record = runs.load(run_id)
    except FileNotFoundError:
        raise UsageError(f"no such run: {run_id}") from None
    sys.stdout.write(record.to_json())
    return 0


def main(argv: list[str]) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        if args.command == "show":
            return _show(args)
        return _run(args, asset=getattr(args, "asset", None))
    except UsageError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
