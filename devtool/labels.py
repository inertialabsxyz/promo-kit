"""The human judgement record — append-only labels under ``devtool/labels/labels.jsonl``.

Committed, not ignored: the labels are evidence, exactly as the Layer 2 baseline is.
"""

from __future__ import annotations

from devtool.models import PreferenceLabel


# Phase 3 stub — owner implements
def append(label: PreferenceLabel) -> None:
    raise NotImplementedError("not implemented: Phase 3")


# Phase 3 stub — owner implements
def load_all() -> list[PreferenceLabel]:
    raise NotImplementedError("not implemented: Phase 3")


# Phase 3 stub — owner implements
def latest_by_comparison() -> dict[str, PreferenceLabel]:
    raise NotImplementedError("not implemented: Phase 3")
