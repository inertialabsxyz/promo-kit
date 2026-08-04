"""The committed reference outputs a change is judged against (requirements §12, Layer 2).

A pairwise gate needs something to compare *to*, so the baseline stores the actual generated text,
not just a score. That is what makes a regression run cheap: only the new side has to be
generated, and the comparison is against exactly the output that was accepted last time rather
than a number whose meaning has drifted.

``make eval-baseline`` captures it by replaying the committed Layer 1 cassettes, so rebuilding it
needs no key and no network. It is committed anyway, in the same spirit as the cassettes: what a
run is judged against has to be a fixed, reviewable artefact rather than something regenerated at
run time. Unlike the cassettes it is *not* keyed by prompt hash — a prompt change is precisely when
the baseline must stay fixed, because it is the thing being changed away from.

Regenerate it deliberately, when a change has been reviewed and accepted, never as part of a run
that is trying to evaluate that change.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

BASELINE_DIR = Path(__file__).resolve().parent / "baseline"

# Only the LLM-authored assets are judged. The poster is a template render (its quality gate is
# EV-5's pixel assertions) and landing is deterministic string assembly unless the opt-in polish
# is enabled, so neither has copy for a rubric to have an opinion about.
JUDGED_ASSETS: tuple[str, ...] = ("social", "email")


@dataclass(frozen=True)
class BaselineEntry:
    """One golden event's accepted output, plus what produced it.

    ``model`` and ``prompt_fingerprint`` are recorded so a comparison can say *what* it is
    comparing against — a baseline whose provenance is unknown is a number without a claim.
    """

    event_id: str
    model: str
    prompt_fingerprint: str
    assets: dict[str, str]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n"


def path_for(event_id: str) -> Path:
    return BASELINE_DIR / f"{event_id}.json"


def save(entry: BaselineEntry) -> Path:
    BASELINE_DIR.mkdir(parents=True, exist_ok=True)
    destination = path_for(entry.event_id)
    destination.write_text(entry.to_json(), encoding="utf-8")
    return destination


def load(event_id: str) -> BaselineEntry:
    raw = json.loads(path_for(event_id).read_text(encoding="utf-8"))
    return BaselineEntry(
        event_id=raw["event_id"],
        model=raw["model"],
        prompt_fingerprint=raw["prompt_fingerprint"],
        assets=raw["assets"],
    )


def available() -> list[str]:
    """Event ids with a committed baseline, sorted so runs are ordered identically everywhere."""
    if not BASELINE_DIR.is_dir():
        return []
    return sorted(p.stem for p in BASELINE_DIR.glob("*.json"))
