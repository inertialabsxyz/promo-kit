"""SEO landing-content generator (architecture §7 "Landing", FR-4).

Deterministic assembly is the base path and needs no LLM: ``metaTitle``/``metaDescription`` from
title + category + date, ``bodyHtml`` from the description, and a schema.org ``Event`` JSON-LD built
only from fields that are actually present. Optional LLM polish of the body copy is opt-in
enrichment (gated by ``PROMOKIT_LANDING_POLISH``) that degrades gracefully — if the provider is
unavailable or fails, the deterministic body stands. No facts are ever invented: date/time, price,
venue, and names pass straight through from the input (EV-8, D2).
"""

from __future__ import annotations

import html
import os
import re
from datetime import datetime
from typing import Any

from promokit.providers import get_provider
from promokit.schemas import EventIn, LandingAsset, Options

# Opt-in flag for the optional LLM body-copy polish. Off by default so the base path is fully
# deterministic and offline; the polish path reads the request-scoped provider when enabled.
POLISH_ENV = "PROMOKIT_LANDING_POLISH"

_META_TITLE_MAX = 60
_META_DESCRIPTION_MAX = 160
_PARA_SPLIT_RE = re.compile(r"\n+")

# Categories that say nothing more than "this is an event". The meta title and the meta description
# treat them as no category, so the host's catch-all values do not give "event event" or "| other".
_GENERIC_CATEGORIES = frozenset({"event", "other"})

_POLISH_SYSTEM = (
    "You are an editor polishing SEO landing-page body copy for a local community event. "
    "Rewrite the supplied description as clean, engaging prose. Do not add, remove, or alter any "
    "facts (dates, prices, venues, names) — use only what is given. Return plain text only, no "
    "HTML and no preamble."
)


def _human_date(event_date: str | None) -> str | None:
    """Format an ISO 8601 date as ``1 August 2026``; fall back to the raw string if unparseable."""
    if not event_date:
        return None
    try:
        parsed = datetime.fromisoformat(event_date)
    except ValueError:
        return event_date.strip() or None
    return f"{parsed.day} {parsed.strftime('%B %Y')}"


def _truncate(text: str, max_len: int) -> str:
    """Trim ``text`` to ``max_len`` on a word boundary, appending an ellipsis when shortened."""
    text = text.strip()
    if len(text) <= max_len:
        return text
    cut = text[: max_len - 1].rstrip()
    if " " in cut:
        cut = cut[: cut.rfind(" ")].rstrip()
    return f"{cut}…"


def _specific_category(category: str | None) -> str | None:
    """The stripped category, or ``None`` when it is absent, blank, or a generic word."""
    if not category or not category.strip():
        return None
    category = category.strip()
    return None if category.casefold() in _GENERIC_CATEGORIES else category


def build_meta_title(title: str, category: str | None = None) -> str:
    """SEO meta title: the event title, optionally suffixed with its category, length-bounded.
    A generic category ("event", "other") adds nothing, so the title stands alone."""
    base = title.strip()
    category = _specific_category(category)
    candidate = f"{base} | {category}" if category else base
    return _truncate(candidate, _META_TITLE_MAX)


def build_meta_description(
    title: str, category: str | None = None, event_date: str | None = None
) -> str:
    """SEO meta description built from the title, category, and date (FR-4). Body copy carries the
    description; this is the search-snippet line. A generic category ("event", "other") reads as
    no category, so the line never says "event event"."""
    human = _human_date(event_date)
    category = _specific_category(category)
    if category and human:
        detail = f"{category} event on {human}"
    elif category:
        detail = f"{category} event"
    elif human:
        detail = f"Event on {human}"
    else:
        detail = ""
    candidate = f"{title.strip()} — {detail}." if detail else f"{title.strip()}."
    return _truncate(candidate, _META_DESCRIPTION_MAX)


def build_body_html(title: str, description: str) -> str:
    """Wrap the event title and description into safe landing body HTML (paragraph per block)."""
    heading = html.escape(title.strip())
    blocks = [block.strip() for block in _PARA_SPLIT_RE.split(description.strip()) if block.strip()]
    paragraphs = "".join(f"<p>{html.escape(block)}</p>" for block in blocks)
    if not paragraphs:
        paragraphs = f"<p>{html.escape(description.strip())}</p>"
    return f"<h1>{heading}</h1>{paragraphs}"


def build_event_jsonld(
    *,
    title: str,
    start: str | None = None,
    venue: str | None = None,
    image: str | None = None,
    price: str | None = None,
    description: str | None = None,
    ticket_url: str | None = None,
) -> dict[str, Any]:
    """Assemble a schema.org ``Event`` JSON-LD from the fields that are present (FR-4, EV-3).

    ``name`` is always set (the title is required). ``startDate`` and ``location`` appear only when
    the event date / venue exist. ``offers`` appears when the event has a price or a ticket
    address, and carries only the one(s) supplied. Every value is the raw input — nothing is
    fabricated (EV-8).
    """
    jsonld: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Event",
        "name": title.strip(),
    }
    if start and start.strip():
        jsonld["startDate"] = start.strip()
    if venue and venue.strip():
        jsonld["location"] = {"@type": "Place", "name": venue.strip()}
    if image and image.strip():
        jsonld["image"] = image.strip()
    if description and description.strip():
        jsonld["description"] = description.strip()
    offer: dict[str, Any] = {}
    if price and price.strip():
        offer["price"] = price.strip()
    if ticket_url and ticket_url.strip():
        offer["url"] = ticket_url.strip()
    if offer:
        jsonld["offers"] = {"@type": "Offer", **offer}
    return jsonld


def _polish_enabled() -> bool:
    """True when the optional LLM body-copy polish is switched on via the env flag."""
    return os.environ.get(POLISH_ENV, "") not in ("", "0", "false", "False")


def _build_polish_prompt(event: EventIn, hint: str | None) -> str:
    """User prompt for the optional polish: the grounded facts plus any steering hint (FR-7)."""
    lines = [f"Event title: {event.title}", f"Description: {event.description}"]
    if event.category:
        lines.append(f"Category: {event.category}")
    if event.eventDate:
        lines.append(f"Date: {event.eventDate}")
    if hint:
        lines.append(f"Steering hint: {hint}")
    return "\n".join(lines)


class LandingGenerator:
    asset = "landing"

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> LandingAsset:
        meta_title = build_meta_title(event.title, event.category)
        meta_description = build_meta_description(event.title, event.category, event.eventDate)
        body_html = build_body_html(event.title, event.description)
        json_ld = build_event_jsonld(
            title=event.title,
            start=event.eventDate,
            venue=event.venue,
            image=event.imageUrl,
            price=event.price,
            description=event.description,
            ticket_url=event.ticketUrl,
        )

        if _polish_enabled():
            body_html = await self._maybe_polish(body_html, event, hint)

        return LandingAsset(
            status="ok",
            metaTitle=meta_title,
            metaDescription=meta_description,
            bodyHtml=body_html,
            jsonLd=json_ld,
        )

    async def _maybe_polish(self, base_html: str, event: EventIn, hint: str | None) -> str:
        """Opt-in LLM polish of the body copy; falls back to ``base_html`` on any failure so the
        deterministic base path is never broken by enrichment."""
        try:
            provider = get_provider()
            completion = await provider.complete(_POLISH_SYSTEM, _build_polish_prompt(event, hint))
            polished = completion.text.strip()
        except Exception:  # noqa: BLE001 - enrichment is best-effort; any failure degrades to base
            return base_html
        if not polished:
            return base_html
        return build_body_html(event.title, polished)
