"""Offline tests for the Layer 2 harness (requirements §12).

The harness decides whether a prompt change ships, so its arithmetic and its bias-cancellation
have to be right for reasons no live run would reveal — a live run that judges wrongly still
returns a confident number. Everything here is deterministic and touches no network: the judge is
substituted, and what is asserted is the harness's own logic.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from quality import baseline, gate
from quality.judge import (
    Comparison,
    Verdict,
    build_judge_prompt,
    opposite_order_id,
    parse_verdict,
    presents_swapped,
)
from quality.test_ev10_copy_quality import build_comparisons

RUBRIC = "Judge which is better."


def _comparison(cid: str) -> Comparison:
    return Comparison(id=cid, context="Event: Jazz Night", candidate_a="AAA", candidate_b="BBB")


def _verdicts(pattern: str) -> list[Verdict]:
    """Build verdicts from a compact string: ``a`` win, ``b`` loss, ``t`` tie."""
    mapping = {"a": "a", "b": "b", "t": "tie"}
    return [
        Verdict(comparison_id=f"c{i}", winner=mapping[ch], reason="", swapped=False)  # type: ignore[arg-type]
        for i, ch in enumerate(pattern)
    ]


# --- Position bias cancellation ---------------------------------------------------------------


def test_presentation_order_is_stable_for_the_same_comparison_id() -> None:
    # Two runs must ask the same question the same way round, or their results are not comparable.
    assert presents_swapped("social:jazz-night-full") == presents_swapped("social:jazz-night-full")


def test_presentation_order_varies_across_comparison_ids() -> None:
    """Both orders must actually occur, otherwise the swap cancels nothing.

    A hash that happened to land every real id on the same parity would leave the judge reading the
    new output first every time — the exact bias this mechanism exists to remove.
    """
    orders = {presents_swapped(f"social:event-{i}") for i in range(40)}
    assert orders == {True, False}


def test_the_candidate_presented_first_follows_the_swap() -> None:
    swapped_id = next(f"c{i}" for i in range(50) if presents_swapped(f"c{i}"))
    straight_id = next(f"c{i}" for i in range(50) if not presents_swapped(f"c{i}"))

    assert build_judge_prompt(RUBRIC, _comparison(straight_id)).index("AAA") < build_judge_prompt(
        RUBRIC, _comparison(straight_id)
    ).index("BBB")
    assert build_judge_prompt(RUBRIC, _comparison(swapped_id)).index("BBB") < build_judge_prompt(
        RUBRIC, _comparison(swapped_id)
    ).index("AAA")


@pytest.mark.parametrize("position", ["one", "two"])
def test_a_verdict_is_mapped_back_out_of_presentation_order(position: str) -> None:
    """The regression guard for the bug that would silently invert every result.

    ``one``/``two`` are positions. If the swap were not undone, a swapped comparison would report
    the baseline as the winner whenever the new output actually won — turning the gate into a
    coin flip that still looked authoritative.
    """
    swapped_id = next(f"c{i}" for i in range(50) if presents_swapped(f"c{i}"))
    straight_id = next(f"c{i}" for i in range(50) if not presents_swapped(f"c{i}"))
    response = f'{{"winner": "{position}", "reason": "clearer"}}'

    straight = parse_verdict(response, straight_id)
    swapped = parse_verdict(response, swapped_id)

    # The same raw answer must name opposite candidates, because it was asked in opposite orders.
    assert straight.winner != swapped.winner
    assert straight.winner == ("a" if position == "one" else "b")
    assert swapped.winner == ("b" if position == "one" else "a")


def test_a_derived_id_is_always_presented_the_other_way_round() -> None:
    """The calibration control's positive case depends on this holding for *every* id.

    Naming the reverse case independently ("positive-rev:x") leaves its order to a second hash, and
    two hashes agree half the time — on a small sample that can show the real copy first in every
    comparison, which a judge with pure first-position bias passes without reading anything.
    """
    for i in range(200):
        cid = f"positive:event-{i}"
        assert presents_swapped(opposite_order_id(cid)) != presents_swapped(cid)


def test_a_derived_id_is_stable_across_calls() -> None:
    # It seeds presentation order, so a derived id that moved between runs would make two
    # calibration runs incomparable for the same reason a moving comparison id would.
    assert opposite_order_id("positive:jazz-night-full") == opposite_order_id(
        "positive:jazz-night-full"
    )


def test_a_tie_is_unaffected_by_presentation_order() -> None:
    swapped_id = next(f"c{i}" for i in range(50) if presents_swapped(f"c{i}"))
    assert parse_verdict('{"winner": "tie", "reason": "same"}', swapped_id).winner == "tie"


# --- Verdict parsing --------------------------------------------------------------------------


def test_a_fenced_json_response_is_parsed() -> None:
    fenced = '```json\n{"winner": "one", "reason": "tighter hook"}\n```'
    assert parse_verdict(fenced, "c0").reason == "tighter hook"


def test_prose_around_the_json_is_tolerated() -> None:
    noisy = 'Here is my assessment.\n{"winner": "two", "reason": "clearer CTA"}\nHope that helps.'
    assert parse_verdict(noisy, "c0").reason == "clearer CTA"


@pytest.mark.parametrize(
    "response",
    [
        "I prefer the first one.",  # no JSON at all
        '{"winner": "candidate one", "reason": "x"}',  # unusable winner value
        '{"reason": "x"}',  # winner missing
    ],
)
def test_an_unusable_judge_response_raises_rather_than_guessing(response: str) -> None:
    # Guessing would fabricate a verdict, and a fabricated verdict is worse than a failed run: it
    # is indistinguishable from a real one in the report.
    with pytest.raises(ValueError):
        parse_verdict(response, "c0")


# --- The regression rule (EV-10) ---------------------------------------------------------------


def test_an_even_split_passes() -> None:
    assert gate.evaluate_regression(_verdicts("ab" * 18)).passed


def test_a_clear_regression_fails() -> None:
    # 36 decided, margin 12.0 — losing 30 of 36 (a difference of 24) is far outside noise.
    result = gate.evaluate_regression(_verdicts("b" * 30 + "a" * 6))
    assert not result.passed
    assert result.losses == 30


def test_the_margin_is_two_standard_deviations_of_the_quantity_it_bounds() -> None:
    """The margin bounds ``losses - wins``, not the win count, and they have different spreads.

    Wins are Binomial(n, 0.5) with sd ``sqrt(n)/2``; the difference ``n - 2*wins`` has sd
    ``sqrt(n)``. Scaling the win count's sd here would silently make ``TOLERANCE_SIGMA = 2``
    behave as a 1-sigma gate and fail roughly one no-op change in eight. Pinned because the whole
    rule rests on it.
    """
    # 36 decided → sd of the difference is sqrt(36) = 6.0 → 2 sigma = 12.0.
    assert gate.allowed_margin(36) == pytest.approx(12.0)
    # A 2-sigma margin must be twice the sd of the win count (sqrt(36)/2 = 3.0), not equal to it.
    assert gate.allowed_margin(36) == pytest.approx(4 * math.sqrt(36) / 2)
    assert gate.allowed_margin(0) == 0.0


def test_the_margin_matches_the_binomial_tail_it_claims() -> None:
    """2 sigma should mean ~2.5% of no-op runs fail, not ~12%.

    Computed exactly from Binomial(36, 0.5) rather than asserted from the formula, so a change to
    the formula that keeps the arithmetic self-consistent but wrong still fails here.
    """
    n = 36
    margin = gate.allowed_margin(n)
    # A run fails when losses - wins > margin, i.e. when wins < (n - margin) / 2.
    failing_wins = [w for w in range(n + 1) if (n - 2 * w) > margin]
    tail = sum(math.comb(n, w) for w in failing_wins) / 2**n
    assert tail < 0.05


def test_the_regression_rule_is_exact_at_its_boundary() -> None:
    """One comparison either side of the line, so the rule cannot drift by an off-by-one."""
    # 36 decided → margin 12.0. 24 losses vs 12 wins is a difference of exactly 12: still noise.
    assert gate.evaluate_regression(_verdicts("b" * 24 + "a" * 12)).passed
    # 25 vs 11 is a difference of 14, over the margin.
    assert not gate.evaluate_regression(_verdicts("b" * 25 + "a" * 11)).passed


def test_ties_are_excluded_rather_than_split() -> None:
    """Ties must not dilute the count, or a noisy judge could mask a real regression.

    Three wins and no losses is a pass on its own; adding thirty ties must not change that, which
    it would if each tie were scored as half a win and half a loss.
    """
    result = gate.evaluate_regression(_verdicts("aaa" + "t" * 30))
    assert result.passed
    assert result.decided == 3
    assert result.ties == 30


def test_the_losing_comparisons_are_named_so_a_failure_is_actionable() -> None:
    verdicts = [
        Verdict(comparison_id="social:long-title", winner="b", reason="filler", swapped=False),
        Verdict(comparison_id="email:jazz", winner="a", reason="", swapped=False),
    ]
    result = gate.evaluate_regression(verdicts)
    assert result.losing_comparisons == ("social:long-title",)
    assert "social:long-title" in gate.report(result, verdicts, "EV-10")
    assert "filler" in gate.report(result, verdicts, "EV-10")


# --- Comparison assembly (EV-10) ---------------------------------------------------------------


def _event_records(event_id: str) -> dict[str, dict[str, Any]]:
    return {event_id: {"event": {"title": "Jazz Night", "description": "An evening of jazz."}}}


def test_a_candidate_identical_to_the_baseline_is_not_judged() -> None:
    """The state of every run made with no prompt change — and it must not cost a judge call.

    Candidates replay the same cassettes the baseline was captured from, so with nothing changed
    both sides are byte-identical. The honest verdict is a tie, ties decide nothing, and a run that
    decided nothing passes the regression rule — so judging them bills per comparison to produce a
    confident PASS for a question never asked.
    """
    event_id = baseline.available()[0]
    entry = baseline.load(event_id)

    assert build_comparisons({event_id: dict(entry.assets)}, _event_records(event_id)) == []


def test_a_changed_candidate_is_judged_with_the_baseline_as_b() -> None:
    event_id = baseline.available()[0]
    entry = baseline.load(event_id)
    changed = dict(entry.assets)
    changed["social"] = changed["social"] + "\n\nBook now at the box office."

    comparisons = build_comparisons({event_id: changed}, _event_records(event_id))

    # Only social moved; the unchanged email is dropped rather than judged against itself.
    assert [c.id for c in comparisons] == [f"social:{event_id}"]
    # `evaluate_regression` reads **a** as the new output and **b** as the accepted baseline, so
    # assembling them the other way round here would invert every verdict the gate sees.
    assert comparisons[0].candidate_a == changed["social"]
    assert comparisons[0].candidate_b == entry.assets["social"]


# --- The directional rule (EV-11) --------------------------------------------------------------


def test_a_steer_that_lands_almost_always_passes() -> None:
    assert gate.evaluate_directional(_verdicts("a" * 9 + "b")).passed


def test_a_steer_that_lands_half_the_time_fails() -> None:
    """The rule EV-11 needs and the regression rule cannot express.

    An even split is a *pass* under the noise margin — correctly, for "did this get worse?". For
    "does the steer work?" it is a broken feature, which is why this is a separate rule.
    """
    even = _verdicts("ab" * 5)
    assert gate.evaluate_regression(even).passed
    assert not gate.evaluate_directional(even).passed


def test_the_directional_rule_is_exact_at_its_boundary() -> None:
    assert gate.evaluate_directional(_verdicts("a" * 7 + "b" * 3)).passed  # exactly 70%
    assert not gate.evaluate_directional(_verdicts("a" * 69 + "b" * 31)).passed  # 69%


def test_a_run_that_decided_nothing_fails_rather_than_passing_vacuously() -> None:
    # All ties means the steer was never shown to do anything; reporting that as success would be
    # the harness lying by omission.
    assert not gate.evaluate_directional(_verdicts("t" * 10)).passed
