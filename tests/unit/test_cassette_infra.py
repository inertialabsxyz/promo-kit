"""Regression tests for the cassette test infrastructure (checklist blocker 7, issues #5/#6).

These guard the *gate itself*: a partial recording state must make cassette-backed modules skip
rather than fail, and a recording pass must write each generator's cassette into its own asset
subdir. Both defects are inert on ``main`` and resurface on the next re-record, which is exactly
the pass the input caps in this phase could have forced.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

import conftest
from conftest import CASSETTE_ROOT, KitCassetteProvider, cassettes_recorded
from promokit.providers.cassette import RECORD_ENV
from promokit.providers.llm import Completion, JSONSchema

SOCIAL_API_TEST = Path(conftest.__file__).parent / "integration" / "test_social_api.py"

SOCIAL_SYSTEM = "You are an expert social media copywriter creating promotional posts."
EMAIL_SYSTEM = "You write announcement emails for a small culture centre."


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


class _ScriptedProvider:
    """Stands in for the real provider on a recording pass — returns text, never a network call."""

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        return Completion(text="recorded", input_tokens=1, output_tokens=1)


@pytest.mark.asyncio
async def test_recording_routes_each_generator_to_its_own_subdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Issue #6: a whole-kit recording pass drives several generators through one provider, so
    # without routing every cassette lands in whichever directory the fixture happened to name —
    # which is how an email payload ended up under cassettes/social/ on main.
    monkeypatch.setenv(RECORD_ENV, "1")
    provider = KitCassetteProvider(
        root=tmp_path,
        model="test-model",
        temperature=0.0,
        real_provider=_ScriptedProvider(),
        record_fallback_asset="social",
    )

    await provider.complete(SOCIAL_SYSTEM, "social user prompt")
    await provider.complete(EMAIL_SYSTEM, "email user prompt")

    social = list((tmp_path / "social").glob("*.json"))
    email = list((tmp_path / "email").glob("*.json"))
    assert len(social) == 1
    assert len(email) == 1
    assert json.loads(social[0].read_text(encoding="utf-8"))["system"] == SOCIAL_SYSTEM
    assert json.loads(email[0].read_text(encoding="utf-8"))["system"] == EMAIL_SYSTEM


@pytest.mark.asyncio
async def test_unrecognised_prompt_records_under_the_fallback_asset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(RECORD_ENV, "1")
    provider = KitCassetteProvider(
        root=tmp_path,
        model="test-model",
        temperature=0.0,
        real_provider=_ScriptedProvider(),
        record_fallback_asset="social",
    )

    await provider.complete("A prompt with no asset marker at all.", "user")

    assert len(list((tmp_path / "social").glob("*.json"))) == 1


def test_no_email_cassettes_are_misfiled_under_social() -> None:
    # Repo-state guard for issue #6: the misfiled payload is identified by its system prompt, not
    # its filename — cassette filenames are content hashes and carry no asset information.
    misfiled = [
        path.name
        for path in (CASSETTE_ROOT / "social").glob("*.json")
        if "announcement emails" in json.loads(path.read_text(encoding="utf-8"))["system"]
    ]
    assert misfiled == []
