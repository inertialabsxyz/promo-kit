"""The enforceable form of the frozen boundary rule (NFR-1).

promo-kit's decoupling requirement is that interaction is solely via the documented HTTP API. The
console is the first in-repo client, so it is the first thing that could quietly break that rule by
reaching into the orchestrator "just for debugging". This test is what stops that.
"""

from __future__ import annotations

import ast
from pathlib import Path

DEVTOOL_DIR = Path(__file__).resolve().parents[2] / "devtool"

FORBIDDEN = (
    "promokit.orchestrator",
    "promokit.generators",
    "promokit.providers",
    "promokit.browser",
    "promokit.app",
)

# The one published contract the console may compile against.
ALLOWED_PROMOKIT_MODULE = "promokit.schemas"


def imported_modules(source: str) -> list[str]:
    """Every module named by an ``import x`` or ``from x import y`` in this source."""
    modules: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
    return modules


def python_files() -> list[Path]:
    return sorted(DEVTOOL_DIR.rglob("*.py"))


def test_devtool_package_has_python_files() -> None:
    # Guards the two walks below against silently passing on an empty match.
    assert python_files(), f"no python files found under {DEVTOOL_DIR}"


def test_devtool_imports_nothing_from_the_service_internals() -> None:
    for path in python_files():
        for module in imported_modules(path.read_text(encoding="utf-8")):
            for forbidden in FORBIDDEN:
                assert module != forbidden and not module.startswith(f"{forbidden}."), (
                    f"{path.relative_to(DEVTOOL_DIR.parent)} imports {module!r}: the console must "
                    "reach the service only over its HTTP API (NFR-1)"
                )


def test_the_only_promokit_import_is_the_wire_schema() -> None:
    for path in python_files():
        for module in imported_modules(path.read_text(encoding="utf-8")):
            if module == "promokit" or module.startswith("promokit."):
                assert module == ALLOWED_PROMOKIT_MODULE, (
                    f"{path.relative_to(DEVTOOL_DIR.parent)} imports {module!r}: "
                    f"{ALLOWED_PROMOKIT_MODULE} is the only import allowed from the service"
                )
