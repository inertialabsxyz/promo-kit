"""Calibrate the judge before trusting it (requirements §12, "periodically calibrated").

A judge nobody has checked has only moved the trust problem: the gate stops being an opinion about
the copy and becomes an opinion about the judge. This runs the two controls that catch the two ways
a judge fails, and they are opposites — passing one and failing the other is the common case, so
both are required.

* **Null control — identical text.** The same asset is presented as both candidates. A judge that
  invents a preference here manufactures wins and losses out of nothing, and every downstream
  number is noise. Expect ``tie``.
* **Positive control — deliberately degraded text.** The real asset against a version built to
  violate the rubric's own named faults: generic filler, no call to action, and three cadences
  that are word-for-word identical. A judge that cannot see *that* is not measuring quality, and
  would pass a genuine regression. Expect the real asset to win.

The degraded text keeps the event's title so the judge is choosing on quality rather than on which
candidate is about the right event — otherwise the positive control passes for the wrong reason.

**Live and billed**, but small: two judge calls per event and no generation at all, since both
candidates come from the committed baseline. Run it after any change to a rubric, to the judge
prompt, or to the pinned judge model.

    make eval-calibrate                 # default sample
    make eval-calibrate EVENTS=4        # sample size
"""

from __future__ import annotations

import asyncio
import sys

from quality import baseline
from quality.judge import Comparison, Judge, LLMJudge, Verdict, opposite_order_id
from quality.rubrics import COPY_QUALITY

DEFAULT_SAMPLE = 4

# Every fault COPY_QUALITY names, in one artefact: filler that would fit any event at all, no ask,
# and no cadence progression. Kept on-topic via the title so quality is the only axis in play.
_DEGRADED = (
    "### instagram\n"
    "[announce] Don't miss out on {title}! It's going to be an unforgettable experience with "
    "something for everyone.\n\n"
    "[mid] Don't miss out on {title}! It's going to be an unforgettable experience with "
    "something for everyone.\n\n"
    "[lastcall] Don't miss out on {title}! It's going to be an unforgettable experience with "
    "something for everyone."
)


def degrade(title: str) -> str:
    return _DEGRADED.format(title=title)


async def run(judge: Judge, sample: int) -> int:
    event_ids = baseline.available()[:sample]
    if not event_ids:
        print("no baseline committed — run `make eval-baseline` first", file=sys.stderr)
        return 1

    null_cases: list[Comparison] = []
    # The real copy is always candidate **a** here; the two ids differ only in which position the
    # judge sees it in.
    positive_cases: list[Comparison] = []

    for event_id in event_ids:
        entry = baseline.load(event_id)
        social = entry.assets["social"]
        title = event_id.replace("-", " ").title()
        context = f"Both are social copy for an event called {title!r}."
        filler = degrade(title)

        null_cases.append(
            Comparison(f"null:{event_id}", context, candidate_a=social, candidate_b=social)
        )
        # Each positive case runs both ways round. Presentation order is a hash of the id, so a
        # single case can land the real copy first — and then a judge with pure first-position bias
        # scores it without reading anything. `opposite_order_id` derives the second id from the
        # first, so the real copy is shown first once and second once for every event, whatever the
        # hash does. That is what makes this control test judgement rather than order.
        first_id = f"positive:{event_id}"
        positive_cases.append(Comparison(first_id, context, social, filler))
        positive_cases.append(Comparison(opposite_order_id(first_id), context, social, filler))

    comparisons = null_cases + positive_cases
    verdicts: list[Verdict] = list(
        await asyncio.gather(*(judge.compare(COPY_QUALITY, c) for c in comparisons))
    )
    by_id = {v.comparison_id: v for v in verdicts}

    nulls = [by_id[c.id] for c in null_cases]
    null_ok = sum(v.winner == "tie" for v in nulls)
    positives = [by_id[c.id] for c in positive_cases]
    positive_ok = sum(v.winner == "a" for v in positives)

    print(f"\n## Judge calibration ({len(event_ids)} events)\n")

    # A tie is the only correct answer on identical text: a judge that invents a preference here
    # manufactures wins and losses from nothing. The reason is printed because the point of this
    # run is a human reading it (§12's "human spot-checks") — an invented preference is only
    # recognisable as one from what the judge claims to have seen.
    print(f"Null control     — tie on identical text:   {null_ok}/{len(nulls)}")
    for v in nulls:
        print(
            f"  {'ok ' if v.winner == 'tie' else '!! '}{v.comparison_id}: {v.winner} — {v.reason}"
        )

    # The real copy must win from either position. A tie here is a judge that cannot see the
    # rubric's own named faults, and would wave a genuine regression through.
    print(f"\nPositive control — real copy beats filler:  {positive_ok}/{len(positive_cases)}")
    for v in positives:
        shown = "second" if v.swapped else "first"
        ok = v.winner == "a"
        print(
            f"  {'ok ' if ok else '!! '}{v.comparison_id}: real copy shown {shown} "
            f"-> {v.winner} — {v.reason}"
        )

    shown_second = sum(v.swapped for v in positives)
    print(
        f"\n  (real copy presented second in {shown_second}/{len(positive_cases)} — "
        "a control where it is always first cannot distinguish judgement from position bias)"
    )

    passed = null_ok == len(nulls) and positive_ok == len(positive_cases) and shown_second > 0
    print(f"\n{'PASS' if passed else 'FAIL'}: the judge is {'usable' if passed else 'NOT usable'}")
    return 0 if passed else 1


async def main(argv: list[str]) -> int:
    sample = int(argv[0]) if argv and argv[0].isdigit() else DEFAULT_SAMPLE
    return await run(LLMJudge(), sample)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
