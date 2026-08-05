"""The human judgement record — append-only labels under ``devtool/labels/labels.jsonl``.

Committed, not ignored: the labels are evidence, exactly as the Layer 2 baseline is.

**Append-only.** A re-label is a change of mind, and it should read as one in the diff rather than
silently overwriting the record of what someone first thought. ``latest_by_comparison`` is what
makes the last word win, and every reader — the API and ``quality.agreement`` — goes through it
rather than the raw list.

The file is committed, hand-editable and merged, so reading it is deliberately forgiving: a missing
file is empty, and a line that is not a label is skipped with a warning. A bad merge must not take
the tool down.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from devtool.models import PreferenceLabel

logger = logging.getLogger(__name__)

LABELS_DIR = Path(__file__).resolve().parent / "labels"
LABELS_PATH = LABELS_DIR / "labels.jsonl"


def append(label: PreferenceLabel) -> None:
    """Add one label to the end of the file.

    ``PreferenceLabel.to_json`` writes the dataclass fields in declaration order with
    ``ensure_ascii=False``, so the same label always serialises to the same bytes. That matters
    because humans read this file as a diff: keys that reordered on every write would make it
    unreviewable.
    """
    LABELS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LABELS_PATH.open("a", encoding="utf-8") as handle:
        handle.write(label.to_json() + "\n")


def load_all() -> list[PreferenceLabel]:
    """Every label ever written, in the order it was written."""
    if not LABELS_PATH.is_file():
        return []

    labels: list[PreferenceLabel] = []
    for number, line in enumerate(LABELS_PATH.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            labels.append(PreferenceLabel.from_json(line))
        except (json.JSONDecodeError, KeyError, TypeError) as bad:
            logger.warning("%s:%d is not a label and was skipped: %s", LABELS_PATH, number, bad)
    return labels


def latest_by_comparison() -> dict[str, PreferenceLabel]:
    """The last label written for each comparison, so a re-label supersedes.

    ``comparison_id`` is a hash of the candidate text, so this can only ever collapse labels of the
    *same* pair — two different pairs never share an id and so can never be conflated.
    """
    return {label.comparison_id: label for label in load_all()}
