"""Read-only access to the golden set (``tests/eval/golden/events.json``).

The same 18 records the Layer 1 evals and the Layer 2 baseline run over, so a run driven from the
console is comparable with a run driven from a gate.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
GOLDEN_PATH = REPO_ROOT / "tests" / "eval" / "golden" / "events.json"


def load_records() -> list[dict[str, Any]]:
    """Every golden record, in file order: ``[{id, event, options?}]``."""
    records: list[dict[str, Any]] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    return records


def records_by_id() -> dict[str, dict[str, Any]]:
    return {record["id"]: record for record in load_records()}


def record_for(event_id: str) -> dict[str, Any]:
    return records_by_id()[event_id]


def event_ids() -> list[str]:
    return [record["id"] for record in load_records()]
