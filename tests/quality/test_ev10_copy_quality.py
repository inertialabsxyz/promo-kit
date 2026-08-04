"""EV-10 — copy quality, as a regression gate (requirements §12, Layer 2).

Regenerates the judged assets for every golden event with a committed baseline, and asks the judge
to compare each against that baseline. The question is not "is this good?" — a rubric score has no
absolute meaning — but "is this worse than what was accepted last time?", which is the question a
prompt or model change actually raises.

**The judging is billed; the generation is not.** Candidates are replayed from the cassettes a
prompt change forces you to re-record anyway, so the only live calls here are the judge's.
Skipped unless ``PROMOKIT_QUALITY=1``; run it with ``make test-quality``.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import pytest

from promokit.config import Settings
from quality import baseline, gate
from quality.generate import generate_many, live_provider
from quality.judge import Comparison, Judge, LLMJudge, Verdict
from quality.make_baseline import replay_provider
from quality.rubrics import COPY_QUALITY

# The judge is a network call per comparison and there are dozens; bounded for the same reason
# generation is.
MAX_CONCURRENT_JUDGEMENTS = 6


async def judge_all(judge: Judge, rubric: str, comparisons: list[Comparison]) -> list[Verdict]:
    limit = asyncio.Semaphore(MAX_CONCURRENT_JUDGEMENTS)

    async def one(comparison: Comparison) -> Verdict:
        async with limit:
            return await judge.compare(rubric, comparison)

    return list(await asyncio.gather(*(one(c) for c in comparisons)))


def build_comparisons(
    current: dict[str, dict[str, str]], records: dict[str, dict[str, Any]]
) -> list[Comparison]:
    """One comparison per (event, judged asset), new output as **a**, baseline as **b**."""
    comparisons = []
    for event_id in sorted(current):
        entry = baseline.load(event_id)
        event = records[event_id]["event"]
        context = (
            "The event these were written for:\n"
            f"Title: {event['title']}\nDescription: {event['description']}"
        )
        for asset in baseline.JUDGED_ASSETS:
            if asset not in entry.assets or asset not in current[event_id]:
                continue
            comparisons.append(
                Comparison(
                    id=f"{asset}:{event_id}",
                    context=f"{context}\n\nThese are both {asset} copy for that event.",
                    candidate_a=current[event_id][asset],
                    candidate_b=entry.assets[asset],
                )
            )
    return comparisons


@pytest.mark.asyncio
async def test_copy_quality_has_not_regressed_against_the_baseline(
    golden_records: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    have_baseline = set(baseline.available())
    if not have_baseline:
        pytest.skip("no baseline committed — run `make eval-baseline` once with a real key")

    records = {r["id"]: r for r in golden_records if r["id"] in have_baseline}

    # Candidates come from the cassettes, not a fresh live pass. A prompt change misses every
    # cassette (the key is a hash of the prompt), so it forces a re-record for Layer 1 anyway —
    # and *that* record pass is the live generation. Replaying it here reuses work already paid
    # for, and makes the candidate side deterministic, so a re-run of this eval judges exactly the
    # same text. What stays live is the judging, which is the part no recording can stand in for.
    #
    # Set PROMOKIT_QUALITY_LIVE=1 to generate against the real provider instead.
    provider = (
        live_provider()
        if os.environ.get("PROMOKIT_QUALITY_LIVE") == "1"
        else replay_provider(Settings())
    )
    try:
        current = await generate_many(list(records.values()), provider)
    except FileNotFoundError as missing:
        pytest.fail(
            "a golden event has no cassette for the current prompts, so there is no candidate to "
            "judge. Re-record with PROMOKIT_RECORD=1 (that pass is the live generation), or set "
            f"PROMOKIT_QUALITY_LIVE=1 to generate here instead.\n  {missing}"
        )
    comparisons = build_comparisons(current, records)

    verdicts = await judge_all(LLMJudge(), COPY_QUALITY, comparisons)
    result = gate.evaluate_regression(verdicts)

    # Printed unconditionally: this layer's value is the report a human reads before shipping a
    # prompt change, not the boolean. `-s` surfaces it; the failure message carries it regardless.
    with capsys.disabled():
        print("\n" + gate.report(result, verdicts, "EV-10 copy quality"))

    assert result.passed, gate.report(result, verdicts, "EV-10 copy quality")
