"""Offline tests for the Layer 2 harness (requirements §12).

The harness decides whether a prompt change ships, so its arithmetic and its bias-cancellation
have to be right for reasons no live run would reveal — a live run that judges wrongly still
returns a confident number. Everything here is deterministic and touches no network: the judge is
substituted, and what is asserted is the harness's own logic.
"""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import pytest
from devtool.models import PreferenceLabel, comparison_id_for

from devtool import labels
from quality import agreement, baseline, gate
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


# --- Judge agreement with the humans (`make eval-agreement`) -----------------------------------
#
# The live half is run by hand, exactly as `calibrate.py` is. What is offline-testable is the part
# that decides anything: the rate, the tie accounting, and the empty case. The judge is scripted.


class ScriptedJudge:
    """Answers in the order it was given, recording what it was asked."""

    def __init__(self, winners: str) -> None:
        self._winners = list(winners)
        self.asked: list[Comparison] = []

    async def compare(self, rubric: str, comparison: Comparison) -> Verdict:
        self.asked.append(comparison)
        winner = {"a": "a", "b": "b", "t": "tie"}[self._winners[len(self.asked) - 1]]
        return Verdict(
            comparison_id=comparison.id,
            winner=winner,  # type: ignore[arg-type]
            reason="scripted",
            swapped=presents_swapped(comparison.id),
        )


def _preference(
    winner: str, candidate_a: str = "AAA", candidate_b: str = "BBB", reason: str = "clearer"
) -> PreferenceLabel:
    comparison_id = comparison_id_for("social", "jazz-night-full", candidate_a, candidate_b)
    return PreferenceLabel(
        comparison_id=comparison_id,
        asset="social",
        event_id="jazz-night-full",
        context="These are both social copy for that event.",
        candidate_a=candidate_a,
        candidate_b=candidate_b,
        source_a="run:r-0001",
        source_b="baseline",
        winner=winner,  # type: ignore[arg-type]
        reason=reason,
        swapped=presents_swapped(comparison_id),
        labeller="andy",
        labelled_at="2026-08-05T10:00:00+00:00",
    )


def _judged(pattern: str) -> list[tuple[PreferenceLabel, Verdict]]:
    """``pattern`` is character pairs: the human's answer then the judge's, ``a``/``b``/``t``."""
    mapping = {"a": "a", "b": "b", "t": "tie"}
    pairs = [pattern[i : i + 2] for i in range(0, len(pattern), 2)]
    return [
        (
            _preference(mapping[human], candidate_a=f"A{i}"),
            Verdict(
                comparison_id=f"c{i}",
                winner=mapping[judge],  # type: ignore[arg-type]
                reason="scripted",
                swapped=False,
            ),
        )
        for i, (human, judge) in enumerate(pairs)
    ]


def test_the_agreement_rate_counts_only_pairs_where_both_sides_chose() -> None:
    result = agreement.evaluate(_judged("aa" + "bb" + "ab"))
    assert (result.decided, result.agreed) == (3, 2)
    assert result.rate == pytest.approx(2 / 3)


def test_ties_are_excluded_from_the_rate_and_counted_apart() -> None:
    """A tie is one side saying it cannot distinguish the two — not half an agreement.

    Splitting them would drag the rate toward the middle and hide both the case where the judge
    invents a preference a human could not see and the case where it is simply blunt.
    """
    result = agreement.evaluate(_judged("aa" + "ta" + "at" + "tt"))

    assert (result.decided, result.agreed) == (1, 1)
    assert result.rate == 1.0
    assert result.human_tie_judge_decided == 1
    assert result.judge_tie_human_decided == 1
    # Agreeing on a tie is neither a win nor a disagreement; it just is not a decided pair.
    assert result.labels == 4


def test_the_threshold_is_exact_at_its_boundary() -> None:
    assert agreement.evaluate(_judged("aa" * 7 + "ab" * 3)).passed  # exactly 70%
    assert not agreement.evaluate(_judged("aa" * 69 + "ab" * 31)).passed  # 69%


def test_a_run_that_decided_nothing_is_not_a_pass() -> None:
    # The whole point of this report is to make an unchecked judge visible; a confident PASS on a
    # comparison never made would do the opposite.
    assert not agreement.evaluate(_judged("tt" * 5)).passed
    assert not agreement.evaluate([]).passed


def test_every_disagreement_carries_both_verdicts_and_both_reasons() -> None:
    """The disagreement list is the actual product.

    A rate says there is a problem; only the human's note beside the judge's reason says whether
    the judge or the rubric is the thing that is wrong.
    """
    result = agreement.evaluate(_judged("ab"))
    [bad] = result.disagreements

    assert (bad.human_winner, bad.judge_winner) == ("a", "b")
    assert (bad.human_reason, bad.judge_reason) == ("clearer", "scripted")

    printed = agreement.report(result)
    assert "social:jazz-night-full" in printed
    assert "clearer" in printed and "scripted" in printed
    assert "FAIL" in printed


def test_the_judge_is_asked_the_pair_the_human_was_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rebuilt from the label's own id, so both answers come back out of the same order.

    Presentation order is a hash of the comparison id. Handing the judge a fresh id would reshuffle
    it, and comparing the two answers would then be comparing positions rather than preferences.
    """
    monkeypatch.setattr(labels, "LABELS_PATH", tmp_path / "labels.jsonl")
    stored = _preference("a")
    labels.append(stored)

    judge = ScriptedJudge("a")
    assert asyncio.run(agreement.run(judge)) == 0

    [asked] = judge.asked
    assert asked.id == stored.comparison_id
    assert (asked.candidate_a, asked.candidate_b) == (stored.candidate_a, stored.candidate_b)
    assert asked.context == stored.context


def test_a_re_label_is_judged_once_with_the_last_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(labels, "LABELS_PATH", tmp_path / "labels.jsonl")
    labels.append(_preference("a", reason="first thoughts"))
    labels.append(_preference("b", reason="on reflection"))

    judge = ScriptedJudge("a")
    exit_code = asyncio.run(agreement.run(judge))

    assert len(judge.asked) == 1
    assert exit_code == 1
    printed = capsys.readouterr().out
    assert "(1 labels)" in printed
    assert "on reflection" in printed
    assert "first thoughts" not in printed


def test_limit_bounds_a_first_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(labels, "LABELS_PATH", tmp_path / "labels.jsonl")
    for i in range(4):
        labels.append(_preference("a", candidate_a=f"A{i}"))

    judge = ScriptedJudge("aaaa")
    assert asyncio.run(agreement.run(judge, limit=2)) == 0
    assert len(judge.asked) == 2


def test_no_labels_reports_nothing_to_check_rather_than_a_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A fresh clone. An unchecked judge is exactly the state this report exists to make visible, so
    # it must not be dressed up as a clean run.
    monkeypatch.setattr(labels, "LABELS_PATH", tmp_path / "labels.jsonl")
    judge = ScriptedJudge("")

    exit_code = asyncio.run(agreement.run(judge))

    assert exit_code == 1
    assert not judge.asked
    assert "nothing to check" in capsys.readouterr().out


def test_the_limit_flag_is_parsed_from_the_command_line() -> None:
    assert agreement.parse_args(["--limit", "5"]) == 5
    assert agreement.parse_args([]) is None
