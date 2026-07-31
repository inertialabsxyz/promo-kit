"""Regression tests for the cassette test infrastructure (checklist blocker 7, issues #5/#6).

These guard the *gate itself*: a partial recording state must make cassette-backed modules skip
rather than fail, and a recording pass must write each generator's cassette into its own asset
subdir. Both defects are inert on ``main`` and resurface on the next re-record, which is exactly
the pass the input caps in this phase could have forced.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

import conftest
from conftest import cassettes_recorded

SOCIAL_API_TEST = Path(conftest.__file__).parent / "integration" / "test_social_api.py"


def _write_cassette(root: Path, asset: str) -> None:
    (root / asset).mkdir(parents=True, exist_ok=True)
    (root / asset / "recorded.json").write_text("{}", encoding="utf-8")


def test_partial_recording_cannot_replay_a_whole_kit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Issue #5: the old guard in test_social_api.py checked only `cassettes/social/*.json`, but two
    # of that module's three tests drive the full /promokit fan-out and need email cassettes too.
    # With social recorded and email not, those tests failed instead of skipping — `make check`
    # went red for a reason unrelated to the change under test.
    monkeypatch.setattr(conftest, "CASSETTE_ROOT", tmp_path)

    _write_cassette(tmp_path, "social")
    assert cassettes_recorded() is False

    _write_cassette(tmp_path, "email")
    assert cassettes_recorded() is True


def _load_social_api_module() -> ModuleType:
    """Import test_social_api.py under a throwaway name, without needing it on ``sys.path``."""
    spec = importlib.util.spec_from_file_location("social_api_under_test", SOCIAL_API_TEST)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_social_api_skip_guard_is_the_shared_predicate() -> None:
    # The fix for issue #5 is structural: the module must defer to conftest's whole-kit predicate
    # instead of keeping its own weaker social-only copy.
    module = _load_social_api_module()
    assert module.cassettes_recorded is cassettes_recorded
    assert not hasattr(module, "_HAS_CASSETTES")
