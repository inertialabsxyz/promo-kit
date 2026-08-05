"""The on-disk run store: one JSON file per run under ``devtool/runs/``.

Git-ignored working state — runs hold generated copy and grow without bound. The store is a
directory of files rather than a database so a run can be read, diffed and deleted by hand, which
is the whole point of a dev tool.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from devtool.models import RunRecord

RUNS_DIR = Path(__file__).resolve().parent / "runs"

_RUN_ID_RE = re.compile(r"^r-(\d{4,})$")
_SUMMARY_FIELDS = (
    "run_id",
    "correlation_id",
    "created_at",
    "event_id",
    "asset",
    "hint",
    "status_code",
    "duration_seconds",
)


def _directory(directory: Path | None) -> Path:
    return RUNS_DIR if directory is None else directory


def path_for(run_id: str, directory: Path | None = None) -> Path:
    return _directory(directory) / f"{run_id}.json"


def next_run_id(directory: Path | None = None) -> str:
    """The next monotonic id, ``r-0001`` upwards. Derived from what is on disk, so a pruned store
    never reissues an id that is still present."""
    highest = 0
    for path in _directory(directory).glob("r-*.json"):
        match = _RUN_ID_RE.match(path.stem)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"r-{highest + 1:04d}"


def save(record: RunRecord, directory: Path | None = None) -> Path:
    target = _directory(directory)
    target.mkdir(parents=True, exist_ok=True)
    destination = path_for(record.run_id, target)
    destination.write_text(record.to_json(), encoding="utf-8")
    return destination


def load(run_id: str, directory: Path | None = None) -> RunRecord:
    return RunRecord.from_json(path_for(run_id, directory).read_text(encoding="utf-8"))


def list_summaries(directory: Path | None = None) -> list[dict[str, Any]]:
    """Every stored run minus its payloads, newest first (ids are monotonic, so id order is age
    order)."""
    target = _directory(directory)
    if not target.is_dir():
        return []
    summaries = [
        {field: record[field] for field in _SUMMARY_FIELDS}
        for record in (
            json.loads(path.read_text(encoding="utf-8"))
            for path in target.glob("r-*.json")
            if _RUN_ID_RE.match(path.stem)
        )
    ]
    return sorted(summaries, key=lambda summary: _run_number(str(summary["run_id"])), reverse=True)


def _run_number(run_id: str) -> int:
    match = _RUN_ID_RE.match(run_id)
    return int(match.group(1)) if match else 0
