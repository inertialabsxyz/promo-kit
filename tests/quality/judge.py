"""The pairwise LLM-as-judge (requirements §12, Layer 2).

**Pairwise, not absolute.** §12 says judge scores "must not regress", and the obvious reading is
an absolute 1-5 rubric score compared against a recorded baseline. In practice absolute scores
drift between runs and across model versions by more than the effect being measured, so a real
regression hides inside judge noise. Asking "which of these two better satisfies the rubric?" is
both more stable and a more direct statement of the question actually being asked.

**Position bias is cancelled, not hoped away.** Judges favour whichever candidate they read first.
Each comparison is presented in an order fixed by a hash of its own id, so roughly half of any run
is swapped, the swap is undone before the verdict is returned, and — because the order is derived
from the id rather than drawn from a stream — the same comparison swaps the same way on every
machine and every run. That is the determinism principle applied to the one place this layer uses
randomness (requirements §12).

The judge returns a preference and a reason. It decides nothing: `gate.py` owns the threshold and
the pass/fail. That keeps the LLM as content and the control flow deterministic.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
from dataclasses import dataclass
from typing import Literal, Protocol

from promokit.config import Settings
from promokit.providers.llm import AnthropicProvider, Completion

Winner = Literal["a", "b", "tie"]

_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

# The judge reads output produced at `Settings.temperature` but must itself be as close to
# deterministic as the API allows, so it is pinned separately at 0.0 rather than inheriting.
JUDGE_TEMPERATURE = 0.0


@dataclass(frozen=True)
class Comparison:
    """One pairwise question: two candidates, plus whatever context the rubric needs.

    ``id`` must be stable across runs — it seeds the position swap, so a changing id would
    silently reshuffle presentation order and make two runs incomparable.
    """

    id: str
    context: str
    candidate_a: str
    candidate_b: str


@dataclass(frozen=True)
class Verdict:
    """The judge's preference, already mapped back out of presentation order."""

    comparison_id: str
    winner: Winner
    reason: str
    swapped: bool


class Judge(Protocol):
    """What `gate.py` depends on. Tests substitute a scripted double for this."""

    async def compare(self, rubric: str, comparison: Comparison) -> Verdict: ...


def presents_swapped(comparison_id: str) -> bool:
    """Whether this comparison shows candidate B first.

    Derived from the id so it is stable across runs, processes and machines — the same comparison
    is always asked the same way round, which is what makes two runs comparable at all.
    """
    digest = hashlib.sha256(comparison_id.encode("utf-8")).digest()
    return digest[0] % 2 == 1


def opposite_order_id(comparison_id: str) -> str:
    """An id guaranteed to be presented in the opposite order to ``comparison_id``.

    Presentation order is a hash, which is right for a judging run — it cancels position bias over
    a set without anyone choosing. It is wrong for a *control* that has to show the same text in
    both positions: two independently named comparisons agree on order half the time, so a control
    built from a pair of names can land its subject first in both, and then a judge with pure
    first-position bias scores a perfect run. Deriving the second id from the first makes the
    coverage a fact rather than a coin flip.
    """
    target = not presents_swapped(comparison_id)
    for suffix in itertools.count(1):
        candidate = f"{comparison_id}~{suffix}"
        if presents_swapped(candidate) == target:
            return candidate
    raise AssertionError("unreachable: half of all ids have the required order")


def build_judge_prompt(rubric: str, comparison: Comparison) -> str:
    """The user prompt: rubric context, then the two candidates in presentation order."""
    first, second = comparison.candidate_a, comparison.candidate_b
    if presents_swapped(comparison.id):
        first, second = second, first

    return "\n\n".join(
        [
            comparison.context,
            f"--- CANDIDATE ONE ---\n{first}",
            f"--- CANDIDATE TWO ---\n{second}",
            (
                'Respond with a single JSON object and nothing else:\n{"winner": "one" | "two" | '
                '"tie", "reason": "<one sentence naming the deciding criterion>"}\n'
                'Use "tie" only when neither candidate is better on any criterion in the rubric — '
                "not merely because the choice is close."
            ),
        ]
    )


def parse_verdict(text: str, comparison_id: str) -> Verdict:
    """Parse the judge's JSON and map its answer back out of presentation order.

    ``one``/``two`` are positions, not candidates. Undoing the swap here — rather than at the call
    site — means every caller sees ``a``/``b`` meaning what it passed in, and the swap cannot be
    forgotten.
    """
    stripped = _JSON_FENCE_RE.sub("", text.strip())
    start, end = stripped.find("{"), stripped.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError(f"judge response contained no JSON object: {text[:200]!r}")

    data = json.loads(stripped[start : end + 1])
    position = str(data.get("winner", "")).strip().lower()
    if position not in {"one", "two", "tie"}:
        raise ValueError(f"judge returned an unusable winner: {position!r}")

    swapped = presents_swapped(comparison_id)
    if position == "tie":
        winner: Winner = "tie"
    elif (position == "one") != swapped:
        winner = "a"
    else:
        winner = "b"

    return Verdict(
        comparison_id=comparison_id,
        winner=winner,
        reason=str(data.get("reason", "")).strip(),
        swapped=swapped,
    )


class LLMJudge:
    """The real judge, backed by the same hardened Anthropic adapter the service uses.

    Reusing `AnthropicProvider` rather than calling the SDK directly inherits its explicit retry
    and timeout bounds, which matters here: a judging run is dozens of sequential calls, and the
    SDK's own 600s default timeout would turn one hung call into a hung run.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        base = settings or Settings()
        model = os.environ.get("PROMOKIT_JUDGE_MODEL", base.model)
        self.model = model
        self._provider = AnthropicProvider(
            base.model_copy(update={"model": model, "temperature": JUDGE_TEMPERATURE})
        )

    async def compare(self, rubric: str, comparison: Comparison) -> Verdict:
        completion: Completion = await self._provider.complete(
            rubric, build_judge_prompt(rubric, comparison)
        )
        return parse_verdict(completion.text, comparison.id)
