"""Email draft generator (architecture §7 "Email"; FR-5, FR-7, NFR-7).

The LLM produces an announcement email's subject line and inner HTML body from the event's facts;
a template then wraps that body with a header/footer and an ``{{unsubscribe}}`` placeholder the
host/ESP fills at send time. promo-kit itself sends nothing (NFR-7). Brand voice is folded in as
few-shot (FR-8) and an optional steering ``hint`` is applied when regenerating (FR-7). Only the
facts the host supplied are given to the model, and it is told to use them verbatim and invent
nothing (EV-8/D2).
"""

from __future__ import annotations

import json
from pathlib import Path

from promokit.brandvoice import resolve_brand_voice
from promokit.config import get_settings
from promokit.providers import get_provider
from promokit.providers.llm import JSONSchema
from promokit.schemas import EmailAsset, EventIn, Options

_TEMPLATE_NAME = "default.html"

# Enforced by the API, not merely asked for in the prompt — see ``social.VARIANTS_SCHEMA``.
DRAFT_SCHEMA: JSONSchema = {
    "type": "object",
    "properties": {"subject": {"type": "string"}, "bodyHtml": {"type": "string"}},
    "required": ["subject", "bodyHtml"],
    "additionalProperties": False,
}

_UNSUBSCRIBE_PLACEHOLDER = "{{unsubscribe}}"

_SYSTEM_PROMPT = (
    "You write announcement emails for a small culture centre. Produce a subject line and an "
    "HTML email body that is warm, concise, and on-brand. Use ONLY the event facts you are given: "
    "never invent a date, time, price, venue, or name that is not supplied, and omit any field "
    "that is missing rather than guessing. The body must be a fragment of valid HTML (paragraphs, "
    "and optionally a heading or list) with no <html>, <head>, or <body> wrapper — it is embedded "
    "inside an email template. Do not include an unsubscribe link; the template adds one. Respond "
    'with ONLY a JSON object of the form {"subject": "...", "bodyHtml": "..."} and nothing else.'
)


def _fact_lines(event: EventIn) -> list[str]:
    """The supplied event facts, one per line. Missing optional fields are omitted, never faked."""
    lines = [f"Title: {event.title}", f"Description: {event.description}"]
    optional = {
        "Category": event.category,
        "Date/time (ISO 8601)": event.eventDate,
        "Venue": event.venue,
        "Price": event.price,
    }
    lines.extend(f"{label}: {value}" for label, value in optional.items() if value)
    return lines


def build_email_prompt(event: EventIn, brand_voice: list[str], hint: str | None = None) -> str:
    """Assemble the user prompt: event facts, optional brand-voice few-shot, optional steer."""
    sections = ["Event facts:", *_fact_lines(event)]
    if brand_voice:
        sections.append("")
        sections.append("Match the tone of these brand-voice examples:")
        sections.extend(f"- {example}" for example in brand_voice)
    if hint:
        sections.append("")
        sections.append(f"Additional steer for this draft: {hint}")
    return "\n".join(sections)


def _parse_completion(text: str) -> tuple[str, str]:
    """Extract ``(subject, bodyHtml)`` from the model's JSON reply.

    The reply is expected to be a JSON object; surrounding prose or code fences are tolerated by
    slicing to the outermost braces. A missing subject or body is an unrecoverable generation
    failure and raises, so the orchestrator surfaces ``status:"error"`` for this asset (FR-9).
    """
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("email model reply was not JSON")
    payload = json.loads(text[start : end + 1])
    subject = str(payload.get("subject", "")).strip()
    body = str(payload.get("bodyHtml", "")).strip()
    if not subject:
        raise ValueError("email model reply had no subject")
    if not body:
        raise ValueError("email model reply had no body")
    return subject, body


def render_email(*, template: str, subject: str, title: str, body: str) -> str:
    """Wrap the model's inner ``body`` in ``template``.

    ``{{subject}}``/``{{title}}``/``{{body}}`` are filled; ``{{unsubscribe}}`` is left in place for
    the host/ESP to substitute at send time (NFR-7).
    """
    return (
        template.replace("{{subject}}", subject)
        .replace("{{title}}", title)
        .replace("{{body}}", body)
    )


def _template_dir() -> Path:
    """Resolve the email template directory, the same way `poster._template_dir` does.

    ``Path(__file__).parents[3] / "templates"`` alone is a **repo-layout** path: under the image's
    site-packages install it resolves to ``/app/.venv/lib/python3.12/templates``, which does not
    exist, so every email failed soft in the container while the offline suite — which runs from a
    checkout, where the fallback happens to resolve — stayed green. The configured path is what the
    image sets; the fallback is only for tests and `uv run` from a checkout.
    """
    configured = get_settings().email_template_dir
    if configured.exists():
        return configured
    return Path(__file__).resolve().parents[3] / "templates" / "email"


def _load_template() -> str:
    return (_template_dir() / _TEMPLATE_NAME).read_text(encoding="utf-8")


class EmailGenerator:
    asset = "email"

    async def generate(
        self, event: EventIn, options: Options, hint: str | None = None
    ) -> EmailAsset:
        provider = get_provider()
        brand_voice = await resolve_brand_voice(options.brandVoiceExamples)
        user = build_email_prompt(event, brand_voice, hint)
        completion = await provider.complete(_SYSTEM_PROMPT, user, DRAFT_SCHEMA)
        subject, body = _parse_completion(completion.text)
        body_html = render_email(
            template=_load_template(), subject=subject, title=event.title, body=body
        )
        return EmailAsset(status="ok", subject=subject, bodyHtml=body_html)
