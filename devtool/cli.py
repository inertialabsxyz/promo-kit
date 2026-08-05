"""Batch driver for the console — sweep the golden set from a terminal.

Invoked by ``make console-run ARGS="..."`` as ``python -m devtool.cli``; the signature below is
what that target depends on and does not change.
"""

from __future__ import annotations

import sys


# Phase 2b stub — owner implements
def main(argv: list[str]) -> int:
    raise NotImplementedError("not implemented: Phase 2b")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
