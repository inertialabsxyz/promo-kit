"""Guards for the live, billed Layer 2 evals (requirements §12).

Everything under ``tests/quality/`` makes real provider calls. Two things stop that happening by
accident, mirroring the discipline already applied to ``PROMOKIT_RECORD``:

* it lives outside ``tests/eval/``, so ``make test-eval`` — the offline CI gate — cannot reach it;
* it refuses to run unless ``PROMOKIT_QUALITY=1`` is set explicitly, so a whole-tree ``pytest``
  collects and skips rather than spending money.

``make test-quality`` sets the variable. Nothing else does.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from quality.generate import load_golden

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "eval" / "golden" / "events.json"

ENABLE_VAR = "PROMOKIT_QUALITY"
DISABLED_REASON = f"live billed evals — set {ENABLE_VAR}=1 to run them (or use `make test-quality`)"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip every test in this directory unless the run was opted into explicitly."""
    if os.environ.get(ENABLE_VAR) == "1":
        return
    skip = pytest.mark.skip(reason=DISABLED_REASON)
    for item in items:
        if Path(str(item.fspath)).parent == Path(__file__).resolve().parent:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def golden_records() -> list[dict[str, Any]]:
    """The frozen golden set (requirements §12), read only."""
    return load_golden(GOLDEN_PATH)
