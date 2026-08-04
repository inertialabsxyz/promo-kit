"""EV-11 — regeneration steering (requirements §12, Layer 2, FR-7).

Asks whether a steering hint actually steers. For each (event, hint) pair the social copy is
generated twice — once plain, once with the hint — and the judge is shown the plain version as the
ORIGINAL and asked which of the two rewrites moves further in the hint's direction.

The plain output is deliberately one of the two candidates. It is the honest control: if the hint
does nothing, the two candidates are equivalent and the judge has no reason to prefer the steered
one, so a broken hint shows up as a coin flip rather than as a confident pass.

Note this is a *directional* gate, not a regression gate — see `gate.evaluate_directional`. A
steer that is obeyed but produces slightly worse copy still passes, because obedience is what FR-7
promises.

**Live and billed.** Skipped unless ``PROMOKIT_QUALITY=1``; run it with ``make test-quality``.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from quality import gate
from quality.generate import generate_assets, live_provider
from quality.judge import Comparison, LLMJudge
from quality.rubrics import STEERING
from quality.test_ev10_copy_quality import judge_all

# A spread of steers over a spread of events. Kept small because each pair costs two generations
# plus a judgement, and the signal here is expected to be strong — a hint that only lands half the
# time fails at any sample size.
STEER_CASES: tuple[tuple[str, str], ...] = (
    ("jazz-night-full", "much more playful and informal"),
    ("evening-lecture", "more formal and academic in tone"),
    ("family-matinee", "aim it at parents of young children specifically"),
    ("charity-gala", "emphasise the charitable cause far more"),
    ("short-punchy", "make it warmer and more personal"),
    ("all-day-market", "focus on the food and drink"),
)


@pytest.mark.asyncio
async def test_a_steering_hint_moves_the_copy_in_its_direction(
    golden_records: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    records = {r["id"]: r for r in golden_records}
    cases = [(eid, hint) for eid, hint in STEER_CASES if eid in records]
    assert cases, "no steer cases matched the golden set"

    provider = live_provider()

    async def pair(event_id: str, hint: str) -> tuple[str, str, str, str]:
        # Social only: EV-11 judges social, and a discarded email is a billed call thrown away.
        plain, steered = await asyncio.gather(
            generate_assets(records[event_id], provider, only=("social",)),
            generate_assets(records[event_id], provider, hint, only=("social",)),
        )
        return event_id, hint, plain["social"], steered["social"]

    results = await asyncio.gather(*(pair(eid, hint) for eid, hint in cases))

    comparisons = [
        Comparison(
            id=f"steer:{event_id}",
            context=(
                f"--- ORIGINAL ---\n{plain}\n\n"
                f'--- STEERING INSTRUCTION ---\n"{hint}"\n\n'
                "Which candidate rewrite moves further in that direction?"
            ),
            candidate_a=steered,
            candidate_b=plain,
        )
        for event_id, hint, plain, steered in results
    ]

    verdicts = await judge_all(LLMJudge(), STEERING, comparisons)
    result = gate.evaluate_directional(verdicts)

    with capsys.disabled():
        print("\n" + gate.report(result, verdicts, "EV-11 regeneration steering"))

    assert result.passed, gate.report(result, verdicts, "EV-11 regeneration steering")
