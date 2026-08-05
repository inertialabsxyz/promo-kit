"""The frozen storage contracts: JSON round-trips, and the two delegation rules."""

from __future__ import annotations

from typing import Any

from devtool.models import (
    ASSETS,
    JUDGED_ASSETS,
    PreferenceLabel,
    RunRecord,
    comparison_id_for,
    presentation_swapped,
)

from quality.judge import presents_swapped

RUN = RunRecord(
    run_id="r-0007",
    correlation_id="console-r-0007",
    created_at="2026-08-05T10:00:00+00:00",
    event_id="jazz-night-full",
    event={"title": "Jazz Night", "description": "Live jazz — with émojis 🎷"},
    options={"platforms": ["instagram", "x"]},
    asset=None,
    hint=None,
    status_code=200,
    duration_seconds=12.5,
    response={"generatedAt": "2026-08-05T10:00:00Z", "assets": {}},
)

LABEL = PreferenceLabel(
    comparison_id="human:social:jazz-night-full:0123456789ab",
    asset="social",
    event_id="jazz-night-full",
    context="Judge these two social posts.",
    candidate_a="Candidate A copy",
    candidate_b="Candidate B copy",
    source_a="run:r-0007",
    source_b="baseline",
    winner="a",
    reason="tighter hook",
    swapped=True,
    labeller="andy",
    labelled_at="2026-08-05T10:05:00+00:00",
)


def test_assets_are_the_four_kit_slots() -> None:
    assert ASSETS == ("social", "poster", "landing", "email")


def test_judged_assets_is_the_layer_2_tuple() -> None:
    assert JUDGED_ASSETS == ("social", "email")


def test_run_record_round_trips_through_json() -> None:
    assert RunRecord.from_json(RUN.to_json()) == RUN


def test_preference_label_round_trips_through_json() -> None:
    assert PreferenceLabel.from_json(LABEL.to_json()) == LABEL


def test_comparison_id_is_stable_across_calls() -> None:
    first = comparison_id_for("social", "jazz-night-full", "aaa", "bbb")
    second = comparison_id_for("social", "jazz-night-full", "aaa", "bbb")
    assert first == second
    assert first.startswith("human:social:jazz-night-full:")
    assert len(first.rsplit(":", 1)[1]) == 12


def test_comparison_id_differs_when_either_candidate_differs() -> None:
    base = comparison_id_for("social", "jazz-night-full", "aaa", "bbb")
    assert base != comparison_id_for("social", "jazz-night-full", "ccc", "bbb")
    assert base != comparison_id_for("social", "jazz-night-full", "aaa", "ccc")
    # Order matters: the same two strings the other way round is a different comparison.
    assert base != comparison_id_for("social", "jazz-night-full", "bbb", "aaa")


def test_comparison_id_is_independent_of_dict_ordering() -> None:
    # Candidates are rendered strings, so however the caller built the record it came from, the
    # same text yields the same id.
    one: dict[str, Any] = {"text": "aaa", "platform": "x"}
    two: dict[str, Any] = {"platform": "x", "text": "aaa"}
    assert comparison_id_for("social", "e", one["text"], "bbb") == comparison_id_for(
        "social", "e", two["text"], "bbb"
    )


def test_presentation_order_delegates_to_the_judge() -> None:
    # The test that catches a future reimplementation of the hash.
    ids = [comparison_id_for("social", f"event-{n}", f"a{n}", f"b{n}") for n in range(40)]
    assert [presentation_swapped(cid) for cid in ids] == [presents_swapped(cid) for cid in ids]
    # And the sample is not degenerate — it covers both orders.
    assert len({presentation_swapped(cid) for cid in ids}) == 2
