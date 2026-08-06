"""Building the pairs a human can label (``prompts/devtool/README.md`` §1, job 2).

Two sources, and both are needed. **Run vs baseline** is the human analogue of EV-10: the baseline
side is exactly what the judge compares against, which is what makes ``make eval-agreement`` a
comparison of the same question rather than two different ones. **Run vs run** is the human
analogue of EV-11: a plain run against a ``regen --hint ...`` run is the steering case.

Both sides are flattened by the Layer 2 harness's own renderers (``quality.generate``), never by a
second implementation here. The human has to read the byte-identical string the judge reads — if
the two renderings differ at all, an agreement rate between them measures the renderings rather
than the copy.

Only ``JUDGED_ASSETS`` are pairable. The poster is a template render whose gate is EV-5's pixel
assertions and landing is deterministic string assembly unless the opt-in polish is enabled, so
neither has copy for a rubric to have an opinion about (``quality.baseline`` says exactly this).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from devtool.models import (
    JUDGED_ASSETS,
    RunRecord,
    comparison_id_for,
    presentation_swapped,
)
from promokit.schemas import EmailAsset, SocialAsset
from quality import baseline
from quality.generate import render_email, render_social

BASELINE_SOURCE = "baseline"

# Each judged asset's wire model and the harness flattener that turns it into the judge's text.
_RENDERERS: dict[str, tuple[type[BaseModel], Callable[[Any], str]]] = {
    "social": (SocialAsset, render_social),
    "email": (EmailAsset, render_email),
}


@dataclass(frozen=True)
class Pair:
    """One question put to a human: two candidates for the same asset of the same event."""

    comparison_id: str
    asset: str
    event_id: str
    context: str
    candidate_a: str
    candidate_b: str
    source_a: str
    source_b: str

    def payload(self, already_labelled: bool) -> dict[str, Any]:
        """The wire shape, with the two candidates already in presentation order.

        Nothing here says which candidate is ``a`` — not a field name, not the ordering, not a
        stray boolean. Position bias is the reason the swap exists at all; a page that could tell
        which side is the new output would leak that to the human, and the label would then measure
        loyalty rather than preference.
        """
        first, second = self.candidate_a, self.candidate_b
        if presentation_swapped(self.comparison_id):
            first, second = second, first
        return {
            "comparison_id": self.comparison_id,
            "asset": self.asset,
            "event_id": self.event_id,
            "context": self.context,
            "source_a": self.source_a,
            "source_b": self.source_b,
            "already_labelled": already_labelled,
            "first": first,
            "second": second,
        }


def context_for(record: RunRecord, asset: str) -> str:
    """The context string, built exactly as ``test_ev10_copy_quality.build_comparisons`` builds it.

    ``quality.agreement`` hands this same string to the judge, so it has to be the one EV-10 would
    have used — a judge given a different framing is answering a different question.
    """
    event = record.event
    return (
        "The event these were written for:\n"
        f"Title: {event.get('title', '')}\n"
        f"Description: {event.get('description', '')}\n\n"
        f"These are both {asset} copy for that event."
    )


def rendered_assets(record: RunRecord) -> dict[str, str]:
    """The run's judged assets, flattened into the text the judge would read.

    Failed assets are dropped: ``status: "error"`` means there is no copy to have an opinion about.
    """
    bodies = _asset_bodies(record)
    rendered: dict[str, str] = {}
    for asset in JUDGED_ASSETS:
        body = bodies.get(asset)
        if not isinstance(body, dict) or body.get("status") != "ok":
            continue
        model, render = _RENDERERS[asset]
        rendered[asset] = render(model.model_validate(body))
    return rendered


def build_pairs(record: RunRecord, other: RunRecord | None = None) -> list[Pair]:
    """The pairs for one run: against ``other`` if given, otherwise against the committed baseline.

    Candidate **a** is always the run named first, matching EV-10's convention that **a** is the
    output under test and **b** is what it is being measured against.
    """
    if record.event_id is None:
        # Both sides have to be about the same event, and an ad-hoc run has no id to match on.
        return []

    if other is not None:
        if other.event_id != record.event_id:
            # A pair is two versions of *one* event's copy. Comparing across events would store a
            # label whose context and `event_id` name only the first run's event, and then
            # `make eval-agreement` would ask the judge to prefer one of two answers to different
            # questions — a disagreement the report could never explain.
            return []
        return _pairs(
            record,
            rendered_assets(record),
            rendered_assets(other),
            f"run:{record.run_id}",
            f"run:{other.run_id}",
        )

    try:
        entry = baseline.load(record.event_id)
    except FileNotFoundError:
        return []
    return _pairs(
        record, rendered_assets(record), entry.assets, f"run:{record.run_id}", BASELINE_SOURCE
    )


def _pairs(
    record: RunRecord,
    left: dict[str, str],
    right: dict[str, str],
    source_a: str,
    source_b: str,
) -> list[Pair]:
    event_id = str(record.event_id)
    pairs: list[Pair] = []
    for asset in JUDGED_ASSETS:
        candidate_a, candidate_b = left.get(asset), right.get(asset)
        # Byte-identical sides are dropped, as `build_comparisons` drops them for the judge — and
        # the reasoning applies harder to a person: asking someone to choose between a string and
        # itself teaches nothing and costs attention.
        if candidate_a is None or candidate_b is None or candidate_a == candidate_b:
            continue
        pairs.append(
            Pair(
                comparison_id=comparison_id_for(asset, event_id, candidate_a, candidate_b),
                asset=asset,
                event_id=event_id,
                context=context_for(record, asset),
                candidate_a=candidate_a,
                candidate_b=candidate_b,
                source_a=source_a,
                source_b=source_b,
            )
        )
    return pairs


def _asset_bodies(record: RunRecord) -> dict[str, Any]:
    """The per-asset bodies of a run, whichever shape it came back in.

    ``POST /promokit`` answers with a kit; ``POST /promokit/regenerate`` answers with the one asset
    on its own, and the record names which.
    """
    if record.asset is not None:
        return {record.asset: record.response}
    assets = record.response.get("assets")
    return assets if isinstance(assets, dict) else {}
