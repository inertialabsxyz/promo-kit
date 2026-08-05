"""Frozen storage contracts for the console.

Field names are ``snake_case`` because this is internal storage; the wire payloads nested inside
``event``, ``options`` and ``response`` keep the service's camelCase verbatim.

Nothing here reads a clock: ``created_at`` and ``labelled_at`` are supplied by the caller, so a
stored artefact is a pure function of its inputs (requirements §12, determinism).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields
from typing import Any, Literal

from quality.baseline import JUDGED_ASSETS
from quality.judge import presents_swapped

__all__ = [
    "ASSETS",
    "JUDGED_ASSETS",
    "PreferenceLabel",
    "RunRecord",
    "comparison_id_for",
    "presentation_swapped",
]

ASSETS: tuple[str, ...] = ("social", "poster", "landing", "email")


@dataclass(frozen=True)
class RunRecord:
    """One call to the service: what was sent, what came back, and how long it took."""

    run_id: str
    correlation_id: str
    created_at: str
    event_id: str | None
    event: dict[str, Any]
    options: dict[str, Any]
    asset: str | None
    hint: str | None
    status_code: int
    duration_seconds: float
    response: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> RunRecord:
        return cls(**{field.name: raw[field.name] for field in fields(cls)})

    @classmethod
    def from_json(cls, text: str) -> RunRecord:
        return cls.from_dict(json.loads(text))


@dataclass(frozen=True)
class PreferenceLabel:
    """One human judgement of a pair, in the shape ``quality.judge.Verdict`` reports.

    Both candidates are stored verbatim rather than as pointers to a run: a judgement is only
    reviewable if what it was made against is a fixed artefact, and ``make eval-agreement`` has to
    hand the judge the exact pair the human saw.
    """

    comparison_id: str
    asset: str
    event_id: str
    context: str
    candidate_a: str
    candidate_b: str
    source_a: str
    source_b: str
    winner: Literal["a", "b", "tie"]
    reason: str
    swapped: bool
    labeller: str
    labelled_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PreferenceLabel:
        return cls(**{field.name: raw[field.name] for field in fields(cls)})

    @classmethod
    def from_json(cls, text: str) -> PreferenceLabel:
        return cls.from_dict(json.loads(text))


def comparison_id_for(asset: str, event_id: str, candidate_a: str, candidate_b: str) -> str:
    """A stable id for one pair, hashed from the candidate text itself.

    Re-labelling the same pair yields the same id, so a re-label supersedes cleanly; labelling
    different text yields a different id, so two labels can never be silently conflated.
    """
    digest = hashlib.sha256(f"{candidate_a}\0{candidate_b}".encode()).hexdigest()[:12]
    return f"human:{asset}:{event_id}:{digest}"


def presentation_swapped(comparison_id: str) -> bool:
    """Whether the human is shown candidate B first.

    Delegates to the judge's own implementation: a human label and a judge verdict are only
    comparable if both cancelled presentation order the same way.
    """
    return presents_swapped(comparison_id)
