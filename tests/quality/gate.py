"""Turning verdicts into a pass/fail (requirements §12, Layer 2).

This module is the *control* half of the layer: the judge expresses a preference, and everything
that decides anything lives here, in ordinary deterministic code. No LLM call happens in this file.

Two rules, because the two evals ask different questions.

**Regression (EV-10)** — "did this change make the copy worse?" Under a null of "no real
difference" each non-tie comparison is a coin flip, so wins are Binomial(n, 0.5) with standard
deviation ``sqrt(n)/2``. The quantity actually thresholded is the *margin* ``losses - wins``, which
is ``n - 2*wins`` and therefore has standard deviation ``2 * sqrt(n)/2 = sqrt(n)`` — twice the
spread of the win count alone. A run fails when that margin exceeds ``TOLERANCE_SIGMA`` of its own
standard deviations, i.e. by more than could plausibly be judge noise. For the current golden set
(18 events x 2 LLM-authored assets = 36 comparisons) the margin's sd is 6.0, so a change fails once
it loses more than 12 comparisons more than it wins. The threshold scales with N, so growing the
golden set tightens the gate automatically rather than silently loosening it.

**Directional (EV-11)** — "did the steer actually steer?" Here a near-total win is the *expected*
result, not evidence of noise: copy rewritten under "make it more playful" should beat the
unsteered original on playfulness almost every time. A noise margin would happily pass a hint that
worked half the time, which is a broken feature. So this rule requires a minimum win rate instead.

Ties are excluded from both counts rather than split. A tie is the judge saying it cannot
distinguish the two — evidence of no difference, not half a win each. Splitting them would drag
every result toward the middle and blunt the signal being measured.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from quality.judge import Verdict

# Two standard deviations: the conventional "unlikely to be noise" line. Deliberately not tighter —
# a quality gate that cries wolf gets ignored, and this one is read by a human before a prompt
# change ships rather than blocking a merge.
TOLERANCE_SIGMA = 2.0

# A steer that lands only two times in three is not a working feature. Set below 1.0 because the
# judge itself is imperfect and some golden events give a hint little room to act on.
MIN_STEER_WIN_RATE = 0.7


@dataclass(frozen=True)
class GateResult:
    """The outcome of one judging run, in the terms a human needs to act on it."""

    wins: int
    losses: int
    ties: int
    passed: bool
    rule: str
    losing_comparisons: tuple[str, ...]

    @property
    def decided(self) -> int:
        """Comparisons where the judge expressed a preference."""
        return self.wins + self.losses

    @property
    def win_rate(self) -> float:
        return self.wins / self.decided if self.decided else 0.0

    def summary(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        return (
            f"{verdict}: {self.wins} win / {self.losses} loss / {self.ties} tie "
            f"({self.decided} decided) — {self.rule}"
        )


def allowed_margin(decided: int, sigma: float = TOLERANCE_SIGMA) -> float:
    """How far losses may exceed wins before the difference stops looking like noise.

    Wins are Binomial(n, 0.5) with standard deviation ``sqrt(n)/2``, but the quantity compared
    against this margin is ``losses - wins == n - 2*wins``, whose standard deviation is twice that:
    ``sqrt(n)``. Scaling the win count's sd instead would make ``sigma=2`` behave as a 1-sigma
    gate — roughly a one-in-eight chance of failing a change that did nothing at all, against the
    one-in-forty the constant advertises. With nothing decided there is nothing to be confident
    about, so the margin is zero and any loss fails — the honest answer for an empty run, not a
    free pass.
    """
    if decided <= 0:
        return 0.0
    return sigma * math.sqrt(decided)


def _tally(verdicts: list[Verdict]) -> tuple[int, int, int]:
    counts = Counter(v.winner for v in verdicts)
    return counts["a"], counts["b"], counts["tie"]


def evaluate_regression(verdicts: list[Verdict], sigma: float = TOLERANCE_SIGMA) -> GateResult:
    """EV-10's rule. Candidate **a** is the new output, candidate **b** the committed baseline."""
    wins, losses, ties = _tally(verdicts)
    margin = allowed_margin(wins + losses, sigma)
    return GateResult(
        wins=wins,
        losses=losses,
        ties=ties,
        passed=(losses - wins) <= margin,
        rule=f"losses may exceed wins by {margin:.1f} ({sigma:g} sigma) before failing",
        losing_comparisons=tuple(v.comparison_id for v in verdicts if v.winner == "b"),
    )


def evaluate_directional(
    verdicts: list[Verdict], min_win_rate: float = MIN_STEER_WIN_RATE
) -> GateResult:
    """EV-11's rule. Candidate **a** is the steered rewrite, candidate **b** the unsteered one."""
    wins, losses, ties = _tally(verdicts)
    decided = wins + losses
    rate = wins / decided if decided else 0.0
    return GateResult(
        wins=wins,
        losses=losses,
        ties=ties,
        # Nothing decided means the steer demonstrated nothing — a failure to show the feature
        # works, not an absence of evidence against it.
        passed=decided > 0 and rate >= min_win_rate,
        rule=f"steered output must win at least {min_win_rate:.0%} of decided (got {rate:.0%})",
        losing_comparisons=tuple(v.comparison_id for v in verdicts if v.winner == "b"),
    )


def report(result: GateResult, verdicts: list[Verdict], title: str) -> str:
    """A human-readable run report. This layer's output is read, not merely asserted on."""
    lines = [f"## {title}", "", result.summary(), ""]
    if result.losing_comparisons:
        reasons = {v.comparison_id: v.reason for v in verdicts}
        lines.append("Comparisons the new output lost:")
        lines.extend(f"  - {cid}: {reasons.get(cid, '')}" for cid in result.losing_comparisons)
    return "\n".join(lines)
