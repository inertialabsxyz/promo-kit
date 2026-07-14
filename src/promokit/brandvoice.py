"""Brand-voice resolution (FR-8).

The host supplies brand-voice examples as either pasted post text or links. Pasted text is the
reliable base path and passes through unchanged. A link is opt-in enrichment: it is fetched and
its text extracted. An unreachable or failed URL is **skipped, not fatal** — graceful degradation
so the base path always works (FR-8/FR-9). Social and email consume the result as few-shot voice.
"""

from __future__ import annotations

import re

import httpx

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_FETCH_TIMEOUT_SECONDS = 5.0


def resolve_brand_voice(examples: list[str]) -> list[str]:
    """Turn raw brand-voice examples into plain-text few-shot snippets.

    Non-URL entries pass through verbatim. URL entries are fetched and reduced to text; any that
    fail to fetch or yield no text are silently dropped.
    """
    resolved: list[str] = []
    for example in examples:
        if _URL_RE.match(example.strip()):
            text = _fetch_text(example.strip())
            if text:
                resolved.append(text)
        else:
            resolved.append(example)
    return resolved


def _fetch_text(url: str) -> str | None:
    """Fetch ``url`` and extract readable text, or ``None`` if it is unreachable/empty."""
    try:
        response = httpx.get(url, timeout=_FETCH_TIMEOUT_SECONDS, follow_redirects=True)
        response.raise_for_status()
    except httpx.HTTPError:
        return None
    text = _strip_html(response.text)
    return text or None


def _strip_html(html: str) -> str:
    """Crudely reduce HTML to whitespace-collapsed text (no heavy parser dependency)."""
    without_tags = _TAG_RE.sub(" ", html)
    return _WS_RE.sub(" ", without_tags).strip()
