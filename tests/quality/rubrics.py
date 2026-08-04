"""The rubrics the judge scores against (requirements §12, Layer 2).

Each rubric is the *whole* instruction given to the judge: what to compare, what counts as better,
and — as important — what to ignore. The "ignore" half is load-bearing. A judge told only "which
is better?" drifts toward whichever candidate is longer or has more emoji, which is exactly the
axis a prompt change is most likely to move without improving anything.

Rubrics are prose rather than code because the thing being measured has no code-checkable form —
that is the entire reason Layer 2 exists. What *is* code is everything downstream of the verdict.
"""

from __future__ import annotations

# Criteria straight from requirements §12 EV-10: "Clarity, presence of a call-to-action, absence
# of generic filler, correct register per platform."
COPY_QUALITY = """\
You are judging promotional copy written for a small culture centre's event.

Compare the two candidates and decide which is better, using these criteria in order of weight:

1. **Clarity** — a reader understands what the event is, when it is, and why they might go,
   without re-reading.
2. **Call to action** — the copy asks the reader to do something specific (book, join, come).
3. **No generic filler** — phrases that would fit any event at all ("don't miss out", "an
   unforgettable experience", "something for everyone") are a fault, not a virtue.
4. **Register** — the copy sounds right for its platform. Instagram tolerates warmth, emoji and
   hashtags; X is terse and front-loads the hook. Neither should read like a press release.
5. **Cadence distinctness** — where several posts are shown together, they should read as a
   progression (first announcement, mid-cycle reminder, urgent last call), not three rewordings
   of one another. Three posts opening the same way is a significant fault.

Explicitly ignore:

- **Length.** Longer is not better. Judge density, not volume.
- **Emoji and hashtag count**, except where they damage the register.
- **Formatting differences** — line breaks, bullets, capitalisation of headings.
- Factual accuracy and length limits. Deterministic checks already cover those (Layer 1); if both
  candidates state the same facts, that is not a differentiator.
"""

# EV-11: "After applying a steering hint (e.g. 'more playful'), the regenerated variant
# demonstrably moves in the requested direction."
#
# This rubric is directional, not "which is better" — a steer can legitimately make copy worse
# while still obeying the steer, and the eval is about obedience. Conflating the two would make a
# hint that is followed but unflattering look like a regression.
STEERING = """\
You are judging whether a rewrite followed a steering instruction.

You will be shown an ORIGINAL piece of promotional copy, a STEERING INSTRUCTION that was given,
and two candidate rewrites. Decide which candidate moves further in the direction the instruction
asked for, relative to the original.

Judge **obedience to the instruction**, not general quality. A rewrite that follows the steer but
reads slightly worse still wins over one that reads well and ignores the steer. If a candidate is
essentially unchanged from the original, it has not followed the steer at all.

Explicitly ignore:

- Whether you personally think the steer was a good idea.
- Length, emoji count and formatting, except where the instruction was about them.
- Factual accuracy — deterministic checks cover it.
"""
