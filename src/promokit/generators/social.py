"""Social copy generator (architecture §7 "Social", FR-2).

Builds a per-platform prompt from system instructions + brand-voice few-shot (FR-8) + the event's
facts + the platform's length/format rules, calls the injected ``LLMProvider`` once per requested
platform, and returns the three promotion-cadence variants (announce → mid → last-call) for each.

The LLM writes the copy; deterministic code owns the contract. The per-platform hard limits
(EV-2: Instagram ≤ 2,200 chars / ≤ 30 hashtags, X ≤ 280 chars total) are enforced here, not left
to the model — the returned text always satisfies its platform's limit. Facts are never invented:
only fields that are present are put in the prompt, and the system prompt forbids fabrication
(EV-8, D2). An optional steering ``hint`` (FR-7) is folded into the prompt when supplied.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Literal

from promokit.brandvoice import resolve_brand_voice
from promokit.providers.context import get_provider
from promokit.providers.llm import JSONSchema, LLMProvider
from promokit.schemas import EventIn, Options, SocialAsset, SocialVariant

CadenceName = Literal["announce", "mid", "lastcall"]
CADENCES: tuple[CadenceName, ...] = ("announce", "mid", "lastcall")
DEFAULT_PLATFORMS: tuple[str, ...] = ("instagram", "x")

# The response shape, enforced by the API rather than requested in the prompt. The user prompt
# still describes the same object: the description is what the model writes *to*, and leaving it
# in keeps every recorded cassette key valid (the key hashes the prompt, not this).
VARIANTS_SCHEMA: JSONSchema = {
    "type": "object",
    "properties": {cadence: {"type": "string"} for cadence in ("announce", "mid", "lastcall")},
    "required": ["announce", "mid", "lastcall"],
    "additionalProperties": False,
}

_HASHTAG_RE = re.compile(r"#\w+")
_MULTISPACE_RE = re.compile(r"[ \t]{2,}")
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


@dataclass(frozen=True)
class PlatformLimit:
    """A platform's EV-2 hard limits: caption length and optional hashtag cap."""

    max_chars: int
    max_hashtags: int | None


# v0 target platforms (FR-2 / architecture §7). An unrecognised platform falls back to a
# permissive limit so a request never crashes on an unknown platform name.
PLATFORM_LIMITS: dict[str, PlatformLimit] = {
    "instagram": PlatformLimit(max_chars=2200, max_hashtags=30),
    "x": PlatformLimit(max_chars=280, max_hashtags=None),
}
_DEFAULT_LIMIT = PlatformLimit(max_chars=2200, max_hashtags=None)


_SYSTEM_BASE = (
    "You are an expert social media copywriter creating promotional posts for local events. "
    "Write in the brand's established voice and keep every post engaging and appropriate for the "
    "target platform.\n"
    "Ground every post strictly in the facts provided: never invent or alter dates, times, "
    "prices, venues, or names. If a detail is not given, simply omit it — do not guess or "
    "fabricate a value.\n"
    "Respond only with the requested JSON object and nothing else."
)


def limit_for(platform: str) -> PlatformLimit:
    """Return the EV-2 limits for ``platform`` (case-insensitive), or the permissive default."""
    return PLATFORM_LIMITS.get(platform.lower(), _DEFAULT_LIMIT)


def count_hashtags(text: str) -> int:
    """Count ``#tag`` tokens in ``text``."""
    return len(_HASHTAG_RE.findall(text))


def _cap_hashtags(text: str, max_hashtags: int) -> str:
    """Drop every hashtag beyond the first ``max_hashtags``, keeping the surrounding copy."""
    matches = list(_HASHTAG_RE.finditer(text))
    if len(matches) <= max_hashtags:
        return text
    out = text
    for match in reversed(matches[max_hashtags:]):
        out = out[: match.start()] + out[match.end() :]
    return _MULTISPACE_RE.sub(" ", out).strip()


def _truncate(text: str, max_chars: int) -> str:
    """Truncate ``text`` to at most ``max_chars``, preferring a word boundary."""
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    return cut.rstrip()


def enforce_limits(text: str, platform: str) -> str:
    """Rebuild ``text`` so it satisfies ``platform``'s EV-2 limits (hashtag cap then length)."""
    limit = limit_for(platform)
    result = text.strip()
    if limit.max_hashtags is not None:
        result = _cap_hashtags(result, limit.max_hashtags)
    return _truncate(result, limit.max_chars)


def _rules_text(limit: PlatformLimit) -> str:
    rules = [f"Keep each caption at or under {limit.max_chars} characters."]
    if limit.max_hashtags is not None:
        rules.append(f"Use no more than {limit.max_hashtags} hashtags.")
    return "Rules:\n" + "\n".join(f"- {rule}" for rule in rules)


def build_system_prompt(examples: list[str]) -> str:
    """System prompt: base copywriter instructions + brand-voice few-shot when supplied (FR-8)."""
    if not examples:
        return _SYSTEM_BASE
    joined = "\n\n".join(f"Example post:\n{example}" for example in examples)
    return f"{_SYSTEM_BASE}\n\nMatch the tone of these brand-voice examples:\n\n{joined}"


def build_user_prompt(event: EventIn, platform: str, hint: str | None = None) -> str:
    """User prompt: only the facts that are present, the platform rules, the cadence, the hint."""
    detail_lines = [f"Title: {event.title}", f"Description: {event.description}"]
    if event.eventDate:
        detail_lines.append(f"Date/time: {event.eventDate}")
    if event.venue:
        detail_lines.append(f"Venue: {event.venue}")
    if event.price:
        detail_lines.append(f"Price: {event.price}")
    if event.category:
        detail_lines.append(f"Category: {event.category}")
    details = "\n".join(detail_lines)

    parts = [
        f"Event details (use only these facts, verbatim):\n{details}",
        f"Target platform: {platform}\n{_rules_text(limit_for(platform))}",
        (
            "Write three posts for this promotion cadence:\n"
            "- announce: the first announcement introducing the event\n"
            "- mid: a mid-cycle reminder that builds momentum\n"
            "- lastcall: an urgent final call shortly before the event"
        ),
    ]
    if hint:
        parts.append(f"Additional steering instruction: {hint}")
    parts.append(
        "Respond with a single JSON object and nothing else, in exactly this form:\n"
        '{"announce": "<post text>", "mid": "<post text>", "lastcall": "<post text>"}'
    )
    return "\n\n".join(parts)


def _extract_json(text: str) -> str:
    stripped = _JSON_FENCE_RE.sub("", text.strip())
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("LLM response did not contain a JSON object")
    return stripped[start : end + 1]


def parse_variants(text: str) -> dict[CadenceName, str]:
    """Parse the model's JSON into the three cadence strings, raising if any is missing."""
    data = json.loads(_extract_json(text))
    if not isinstance(data, dict):
        raise ValueError("LLM response JSON was not an object")
    result: dict[CadenceName, str] = {}
    for cadence in CADENCES:
        value = data.get(cadence)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"LLM response missing '{cadence}' variant")
        result[cadence] = value.strip()
    return result


class SocialGenerator:
    asset = "social"

    async def _generate_for_platform(
        self,
        provider: LLMProvider,
        event: EventIn,
        platform: str,
        system: str,
        hint: str | None,
    ) -> list[SocialVariant]:
        """One platform's round trip: prompt → completion → parse → EV-2 enforcement.

        Exceptions propagate untouched so the orchestrator can fail the whole asset soft (FR-9).
        """
        completion = await provider.complete(
            system, build_user_prompt(event, platform, hint), VARIANTS_SCHEMA
        )
        parsed = parse_variants(completion.text)
        return [
            SocialVariant(
                variant=cadence,
                platform=platform,
                text=enforce_limits(parsed[cadence], platform),
            )
            for cadence in CADENCES
        ]

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> SocialAsset:
        provider = get_provider()
        system = build_system_prompt(await resolve_brand_voice(options.brandVoiceExamples))
        platforms = options.platforms or list(DEFAULT_PLATFORMS)

        # Fan the platform calls out concurrently: wall clock is the slowest single platform, not
        # the sum of the round trips. `gather` yields results in argument order, so flattening it
        # keeps variant ordering identical to the sequential version.
        per_platform = await asyncio.gather(
            *(
                self._generate_for_platform(provider, event, platform, system, hint)
                for platform in platforms
            )
        )
        variants = [variant for platform_variants in per_platform for variant in platform_variants]
        return SocialAsset(status="ok", variants=variants)
