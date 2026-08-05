"""Does the judge agree with the humans? (requirements §12, "periodically calibrated").

`calibrate.py` proves the judge against *synthetic* controls: tie on identical text, prefer real
copy over deliberately rubric-violating filler. Both are necessary and neither involves a person,
so until there is a human signal in the loop the Layer 2 gate is an unchecked opinion about an
unchecked judge. This module supplies the missing half: it reads the preference labels the dev
console records (`devtool/labels/labels.jsonl`) and asks the real judge the same questions.

**Apples to apples, because the label carries the comparison id.** Presentation order is a hash of
that id, so rebuilding a `Comparison` from a label shows the judge the pair in the *same* order the
human saw it in — and both answers arrive already mapped back out of that order, the human's by
`server.winner_for` and the judge's by `judge.parse_verdict`. Comparing a human's `a` with a
judge's `a` is therefore comparing preferences rather than positions.

**The judge is content; the gate is code.** The rate and the threshold below are computed here, in
ordinary deterministic code; the model expresses a preference and decides nothing. But the boolean
is not the point — the disagreement list is. A rate alone says there is a problem; the list, with
the human's note beside the judge's reason, is what says whether the judge or the rubric is wrong.

**Live and billed**, but tiny: one judge call per label and no generation at all, since both
candidates are stored verbatim on the label. Reachable from neither `make check` nor
`make test-eval`.

    make eval-agreement                  # every label
    make eval-agreement ARGS="--limit 5" # the first few, so a first run is cheap
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass

from devtool.labels import latest_by_comparison
from devtool.models import PreferenceLabel

from quality.judge import Comparison, Judge, LLMJudge, Verdict
from quality.rubrics import COPY_QUALITY

# One network call per label, bounded for the same reason `test_ev10_copy_quality` bounds its own.
MAX_CONCURRENT_JUDGEMENTS = 6

# Below this the judge is not tracking the humans closely enough for the Layer 2 gate to mean what
# it claims. Chance alone scores 50% on a decided pair, so the bar has to sit clearly above that;
# it sits at 0.7 rather than higher because a pairwise rubric produces genuinely close calls on
# which two careful people would also split, and a calibration report that cries wolf gets ignored.
# The same reasoning, and the same number, as `gate.MIN_STEER_WIN_RATE`.
MIN_AGREEMENT_RATE = 0.7


@dataclass(frozen=True)
class Disagreement:
    """One pair where both sides chose and they chose differently — the actual product here."""

    comparison_id: str
    asset: str
    event_id: str
    human_winner: str
    human_reason: str
    judge_winner: str
    judge_reason: str


@dataclass(frozen=True)
class Agreement:
    """One agreement run, in the terms a human needs to act on it."""

    labels: int
    decided: int
    agreed: int
    human_tie_judge_decided: int
    judge_tie_human_decided: int
    disagreements: tuple[Disagreement, ...]

    @property
    def rate(self) -> float:
        return self.agreed / self.decided if self.decided else 0.0

    @property
    def passed(self) -> bool:
        # Nothing decided is not a pass: it is the absence of the check this module exists to make.
        return self.decided > 0 and self.rate >= MIN_AGREEMENT_RATE


def comparison_for(label: PreferenceLabel) -> Comparison:
    """The judge's question, rebuilt from the label's own record of what the human was shown."""
    return Comparison(
        id=label.comparison_id,
        context=label.context,
        candidate_a=label.candidate_a,
        candidate_b=label.candidate_b,
    )


def evaluate(judged: list[tuple[PreferenceLabel, Verdict]]) -> Agreement:
    """Score the run. Ties are excluded, never split (`.claude/rules/testing.md`).

    A tie is one side saying it cannot distinguish the two — evidence of no difference, not half an
    agreement. The two mixed cases are counted separately rather than folded together because they
    say different things: a judge that decides where a human could not may be reading a real
    difference or inventing one, and a judge that ties where a human chose is simply blunt.
    """
    decided = agreed = human_tie = judge_tie = 0
    disagreements: list[Disagreement] = []

    for label, verdict in judged:
        if label.winner == "tie" and verdict.winner == "tie":
            continue
        if label.winner == "tie":
            human_tie += 1
            continue
        if verdict.winner == "tie":
            judge_tie += 1
            continue
        decided += 1
        if label.winner == verdict.winner:
            agreed += 1
        else:
            disagreements.append(
                Disagreement(
                    comparison_id=label.comparison_id,
                    asset=label.asset,
                    event_id=label.event_id,
                    human_winner=label.winner,
                    human_reason=label.reason,
                    judge_winner=verdict.winner,
                    judge_reason=verdict.reason,
                )
            )

    return Agreement(
        labels=len(judged),
        decided=decided,
        agreed=agreed,
        human_tie_judge_decided=human_tie,
        judge_tie_human_decided=judge_tie,
        disagreements=tuple(disagreements),
    )


def report(result: Agreement) -> str:
    """The run's real output: the rate, the two tie counts, and every disagreement in full."""
    lines = [
        f"## Judge agreement ({result.labels} labels)",
        "",
        f"Agreement on decided pairs: {result.agreed}/{result.decided} ({result.rate:.0%})",
        f"Human tie, judge decided: {result.human_tie_judge_decided}    "
        f"Judge tie, human decided: {result.judge_tie_human_decided}",
    ]
    if result.disagreements:
        lines.extend(["", "Disagreements:"])
        for bad in result.disagreements:
            # Both verdicts with both reasons, side by side. Whichever of the two is wrong, this is
            # the only place a reader can see which — the rate on its own cannot tell them.
            head = f"  {bad.asset}:{bad.event_id} — "
            lines.append(f'{head}human: {bad.human_winner} ("{bad.human_reason}")')
            lines.append(f'{" " * len(head)}judge: {bad.judge_winner} ("{bad.judge_reason}")')
    lines.extend(
        [
            "",
            f"{'PASS' if result.passed else 'FAIL'}: the judge agrees with the humans on "
            f"{result.rate:.0%} of decided pairs (needs {MIN_AGREEMENT_RATE:.0%})",
        ]
    )
    return "\n".join(lines)


async def judge_all(judge: Judge, labels: list[PreferenceLabel]) -> list[Verdict]:
    limit = asyncio.Semaphore(MAX_CONCURRENT_JUDGEMENTS)

    async def one(label: PreferenceLabel) -> Verdict:
        async with limit:
            return await judge.compare(COPY_QUALITY, comparison_for(label))

    return list(await asyncio.gather(*(one(label) for label in labels)))


async def run(judge: Judge, limit: int | None = None) -> int:
    # `latest_by_comparison`, never the raw list: a re-label supersedes rather than being judged
    # twice. Sorted by id so `--limit 5` picks the same five on every run.
    labels = sorted(latest_by_comparison().values(), key=lambda label: label.comparison_id)
    if limit is not None:
        labels = labels[:limit]

    if not labels:
        # Reported as nothing to check, never as a pass. An unchecked judge is precisely the state
        # this module exists to make visible, so it must not be dressed up as a clean run —
        # `test_ev10_copy_quality` skips rather than passing vacuously for the same reason.
        print("\n## Judge agreement\n")
        print(
            "No labels recorded, so there is nothing to check. Drive the console "
            "(`make console`), open /compare?run_id=<id>, and label a few pairs first."
        )
        return 1

    verdicts = await judge_all(judge, labels)
    result = evaluate(list(zip(labels, verdicts, strict=True)))
    print(f"\n{report(result)}")
    return 0 if result.passed else 1


def parse_args(argv: list[str]) -> int | None:
    if "--limit" in argv:
        return int(argv[argv.index("--limit") + 1])
    return None


async def main(argv: list[str]) -> int:
    return await run(LLMJudge(), parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
