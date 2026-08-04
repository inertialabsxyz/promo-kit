"""Unit tests for the social generator's deterministic logic (FR-2, EV-2, EV-8, FR-7).

Everything here runs offline with no provider: the EV-2 length/hashtag enforcement, the
variant × platform matrix (via a fixed fake provider), prompt building, hint folding, and
fact grounding in the prompt.
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from promokit.generators.social import (
    CADENCES,
    build_system_prompt,
    build_user_prompt,
    count_hashtags,
    enforce_limits,
    limit_for,
    parse_variants,
)
from promokit.providers.context import use_provider
from promokit.providers.llm import Completion, JSONSchema
from promokit.schemas import EventIn, Options

# --- EV-2: per-platform length + hashtag enforcement ---------------------------------------


def test_x_caption_trimmed_to_280() -> None:
    long_text = "word " * 200  # 1000 chars
    result = enforce_limits(long_text, "x")
    assert len(result) <= 280


def test_x_caption_within_limit_is_unchanged() -> None:
    text = "Come to Quiz Night this Friday! #quiz"
    assert enforce_limits(text, "x") == text
    assert len(enforce_limits(text, "x")) <= 280


def test_instagram_caption_trimmed_to_2200() -> None:
    long_text = "a" * 5000
    result = enforce_limits(long_text, "instagram")
    assert len(result) <= 2200


def test_instagram_hashtags_capped_at_30() -> None:
    tags = " ".join(f"#tag{i}" for i in range(40))
    text = f"Big event this weekend! {tags}"
    result = enforce_limits(text, "instagram")
    assert count_hashtags(result) <= 30


def test_instagram_keeps_first_30_hashtags() -> None:
    tags = " ".join(f"#tag{i}" for i in range(40))
    result = enforce_limits(tags, "instagram")
    assert "#tag0" in result
    assert "#tag29" in result
    assert "#tag30" not in result


def test_x_has_no_hashtag_cap_only_length() -> None:
    # 20 short hashtags fit under 280 chars, so none are removed.
    tags = " ".join(f"#t{i}" for i in range(20))
    result = enforce_limits(tags, "x")
    assert count_hashtags(result) == 20
    assert len(result) <= 280


def test_platform_name_is_case_insensitive() -> None:
    assert limit_for("Instagram").max_chars == 2200
    assert limit_for("X").max_chars == 280


def test_unknown_platform_uses_permissive_default() -> None:
    text = "some copy #a #b"
    assert enforce_limits(text, "linkedin") == text


# --- Prompt building, hint folding, fact grounding (EV-8, FR-7, FR-8) -----------------------

FULL_EVENT = EventIn(
    title="Jazz Night at the Old Mill",
    description="An intimate evening of live jazz.",
    eventDate="2026-08-01T19:00:00+01:00",
    venue="The Old Mill, Riverside Hall",
    price="£15",
    category="Music",
)


def test_user_prompt_includes_all_present_facts_verbatim() -> None:
    prompt = build_user_prompt(FULL_EVENT, "instagram")
    assert "Jazz Night at the Old Mill" in prompt
    assert "2026-08-01T19:00:00+01:00" in prompt
    assert "The Old Mill, Riverside Hall" in prompt
    assert "£15" in prompt


def test_user_prompt_omits_absent_optional_fields() -> None:
    minimal = EventIn(title="Tea", description="Cake too.")
    prompt = build_user_prompt(minimal, "x")
    assert "Venue:" not in prompt
    assert "Price:" not in prompt
    assert "Date/time:" not in prompt


def test_user_prompt_states_platform_limits() -> None:
    assert "2200" in build_user_prompt(FULL_EVENT, "instagram")
    assert "30 hashtags" in build_user_prompt(FULL_EVENT, "instagram")
    assert "280" in build_user_prompt(FULL_EVENT, "x")


def test_hint_is_folded_into_prompt() -> None:
    prompt = build_user_prompt(FULL_EVENT, "x", hint="more playful, mention free parking")
    assert "more playful, mention free parking" in prompt


def test_no_hint_leaves_no_steering_line() -> None:
    assert "Additional steering" not in build_user_prompt(FULL_EVENT, "x")


def test_system_prompt_includes_brand_voice_examples() -> None:
    system = build_system_prompt(["Post one!", "Post two!"])
    assert "Post one!" in system
    assert "Post two!" in system


def test_system_prompt_forbids_fabrication() -> None:
    system = build_system_prompt([])
    assert "fabricate" in system.lower() or "invent" in system.lower()


# --- Response parsing -----------------------------------------------------------------------


def test_parse_variants_reads_all_three_cadences() -> None:
    payload = json.dumps({"announce": "a", "mid": "m", "lastcall": "l"})
    parsed = parse_variants(payload)
    assert parsed == {"announce": "a", "mid": "m", "lastcall": "l"}


def test_parse_variants_tolerates_code_fences() -> None:
    payload = '```json\n{"announce": "a", "mid": "m", "lastcall": "l"}\n```'
    assert parse_variants(payload)["announce"] == "a"


def test_parse_variants_raises_on_missing_cadence() -> None:
    with pytest.raises(ValueError):
        parse_variants(json.dumps({"announce": "a", "mid": "m"}))


# --- Variant × platform matrix (via a fixed fake provider) ----------------------------------


class _FixedProvider:
    """Returns the same JSON for every call — content is irrelevant to the matrix test."""

    def __init__(self, text: str) -> None:
        self._text = text

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        return Completion(text=self._text, input_tokens=0, output_tokens=0)


@pytest.mark.asyncio
async def test_generate_produces_cadence_by_platform_matrix() -> None:
    from promokit.generators.social import SocialGenerator

    provider = _FixedProvider(json.dumps({"announce": "a", "mid": "m", "lastcall": "l"}))
    options = Options(platforms=["instagram", "x"])
    with use_provider(provider):
        asset = await SocialGenerator().generate(FULL_EVENT, options)

    assert asset.status == "ok"
    got = {(v.platform, v.variant) for v in asset.variants}
    expected = {(p, c) for p in ("instagram", "x") for c in CADENCES}
    assert got == expected


@pytest.mark.asyncio
async def test_generate_enforces_limits_on_returned_text() -> None:
    from promokit.generators.social import SocialGenerator

    over_x = "word " * 200  # 1000 chars, must be trimmed for X
    provider = _FixedProvider(json.dumps({"announce": over_x, "mid": over_x, "lastcall": over_x}))
    with use_provider(provider):
        asset = await SocialGenerator().generate(FULL_EVENT, Options(platforms=["x"]))

    for variant in asset.variants:
        assert len(variant.text) <= 280


# --- Per-platform concurrency (blocker 2 / issue #4) ----------------------------------------
#
# No content-bearing test can catch a re-serialised loop: every one of them replays cassettes and
# cassette reads are instant. Only a provider double that actually spends wall-clock time makes
# the sum-of-round-trips shape visible.

_CALL_DELAY = 0.2


class _SlowRecordingProvider:
    """Sleeps on every call and records when each one started, so overlap is measurable."""

    def __init__(self, text: str, delay: float = _CALL_DELAY) -> None:
        self._text = text
        self._delay = delay
        self.starts: list[float] = []

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        self.starts.append(time.perf_counter())
        await asyncio.sleep(self._delay)
        return Completion(text=self._text, input_tokens=0, output_tokens=0)


@pytest.mark.asyncio
async def test_generate_calls_platforms_concurrently() -> None:
    from promokit.generators.social import SocialGenerator

    provider = _SlowRecordingProvider(json.dumps({"announce": "a", "mid": "m", "lastcall": "l"}))
    started = time.perf_counter()
    with use_provider(provider):
        asset = await SocialGenerator().generate(FULL_EVENT, Options(platforms=["instagram", "x"]))
    elapsed = time.perf_counter() - started

    assert len(provider.starts) == 2
    # Sequential execution cannot start the second call until the first has slept `_CALL_DELAY`.
    assert max(provider.starts) - min(provider.starts) < _CALL_DELAY / 2
    # Wall clock is the slowest single platform, not the sum of both round trips.
    assert elapsed < 2 * _CALL_DELAY
    assert asset.status == "ok"


@pytest.mark.asyncio
async def test_concurrent_generate_keeps_platform_then_cadence_order() -> None:
    from promokit.generators.social import SocialGenerator

    provider = _SlowRecordingProvider(json.dumps({"announce": "a", "mid": "m", "lastcall": "l"}))
    with use_provider(provider):
        asset = await SocialGenerator().generate(FULL_EVENT, Options(platforms=["instagram", "x"]))

    assert [(v.platform, v.variant) for v in asset.variants] == [
        ("instagram", "announce"),
        ("instagram", "mid"),
        ("instagram", "lastcall"),
        ("x", "announce"),
        ("x", "mid"),
        ("x", "lastcall"),
    ]


@pytest.mark.asyncio
async def test_generate_propagates_platform_failure_for_failsoft() -> None:
    """FR-9: a per-platform failure must escape `generate` so the orchestrator marks the asset."""
    from promokit.generators.social import SocialGenerator

    class _BadJsonProvider:
        async def complete(
            self, system: str, user: str, schema: JSONSchema | None = None
        ) -> Completion:
            return Completion(text="not json at all", input_tokens=0, output_tokens=0)

    with use_provider(_BadJsonProvider()):
        with pytest.raises(ValueError):
            await SocialGenerator().generate(FULL_EVENT, Options(platforms=["instagram", "x"]))
