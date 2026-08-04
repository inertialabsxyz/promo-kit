"""Unit tests for the email generator (FR-5, FR-7, NFR-7, EV-4, EV-8).

Everything here runs offline. The deterministic pieces — prompt building, JSON parsing, and
template wrapping — need no provider. The end-to-end ``generate`` path uses a tiny fake provider
that returns fixed JSON, so the contract (subject present, valid HTML body, ``{{unsubscribe}}``
placeholder preserved) is exercised without any network or cassette.
"""

from __future__ import annotations

from html.parser import HTMLParser

import pytest

from promokit.generators.email import (
    EmailGenerator,
    build_email_prompt,
    render_email,
)
from promokit.generators.email import (
    _parse_completion as parse_completion,
)
from promokit.providers import use_provider
from promokit.providers.llm import Completion, JSONSchema
from promokit.schemas import EmailAsset, EventIn, Options

_TEMPLATE = (
    "<!DOCTYPE html><html><head><title>{{subject}}</title></head>"
    "<body><h1>{{title}}</h1><main>{{body}}</main>"
    "<footer>{{unsubscribe}}</footer></body></html>"
)


class _ParseCheck(HTMLParser):
    """A permissive parse: raises on the malformed markup ``HTMLParser`` does catch."""

    def error(self, message: str) -> None:  # pragma: no cover - HTMLParser rarely calls this
        raise ValueError(message)


def assert_parseable_html(html: str) -> None:
    _ParseCheck().feed(html)


class _JsonProvider:
    """Fake ``LLMProvider`` returning a fixed JSON reply — no network, deterministic."""

    def __init__(self, text: str) -> None:
        self._text = text

    async def complete(
        self, system: str, user: str, schema: JSONSchema | None = None
    ) -> Completion:
        return Completion(text=self._text, input_tokens=0, output_tokens=0)


JAZZ = EventIn(
    title="Jazz Night at the Old Mill",
    description="An intimate evening of live jazz.",
    eventDate="2026-08-01T19:00:00+01:00",
    venue="The Old Mill, Riverside Hall",
    price="£15",
)


# --- Prompt building --------------------------------------------------------------------------


def test_prompt_includes_supplied_facts_verbatim() -> None:
    prompt = build_email_prompt(JAZZ, brand_voice=[])
    assert "Jazz Night at the Old Mill" in prompt
    assert "2026-08-01T19:00:00+01:00" in prompt
    assert "The Old Mill, Riverside Hall" in prompt
    assert "£15" in prompt


def test_prompt_omits_missing_optional_fields() -> None:
    event = EventIn(title="Litter Pick", description="Tidy the towpath.")
    prompt = build_email_prompt(event, brand_voice=[])
    assert "Venue" not in prompt
    assert "Price" not in prompt
    assert "Category" not in prompt


def test_prompt_folds_in_brand_voice_examples() -> None:
    prompt = build_email_prompt(JAZZ, brand_voice=["Warm and playful, see you there!"])
    assert "Warm and playful, see you there!" in prompt


def test_prompt_folds_in_steering_hint() -> None:
    prompt = build_email_prompt(JAZZ, brand_voice=[], hint="make it more urgent")
    assert "make it more urgent" in prompt


def test_prompt_without_hint_has_no_steer_line() -> None:
    prompt = build_email_prompt(JAZZ, brand_voice=[])
    assert "Additional steer" not in prompt


# --- Completion parsing -----------------------------------------------------------------------


def test_parse_completion_reads_subject_and_body() -> None:
    subject, body = parse_completion('{"subject": "Come to Jazz Night", "bodyHtml": "<p>Hi</p>"}')
    assert subject == "Come to Jazz Night"
    assert body == "<p>Hi</p>"


def test_parse_completion_tolerates_surrounding_fences() -> None:
    raw = '```json\n{"subject": "S", "bodyHtml": "<p>B</p>"}\n```'
    subject, body = parse_completion(raw)
    assert subject == "S"
    assert body == "<p>B</p>"


@pytest.mark.parametrize(
    "raw",
    [
        "not json at all",
        '{"bodyHtml": "<p>B</p>"}',  # missing subject
        '{"subject": "S"}',  # missing body
        '{"subject": "", "bodyHtml": "<p>B</p>"}',  # empty subject
    ],
)
def test_parse_completion_raises_on_incomplete_reply(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_completion(raw)


# --- Template wrapping ------------------------------------------------------------------------


def test_render_email_preserves_unsubscribe_placeholder() -> None:
    html = render_email(
        template=_TEMPLATE, subject="S", title="Jazz Night", body="<p>Come along</p>"
    )
    assert "{{unsubscribe}}" in html


def test_render_email_fills_subject_title_and_body() -> None:
    html = render_email(
        template=_TEMPLATE, subject="Subj", title="Jazz Night", body="<p>Come along</p>"
    )
    assert "{{subject}}" not in html and "{{title}}" not in html and "{{body}}" not in html
    assert "Subj" in html and "Jazz Night" in html and "<p>Come along</p>" in html


def test_render_email_produces_parseable_html() -> None:
    html = render_email(template=_TEMPLATE, subject="S", title="T", body="<p>Body</p>")
    assert_parseable_html(html)
    assert html.lstrip().startswith("<!DOCTYPE html>")


# --- End-to-end generate (fake provider) ------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_returns_ok_email_with_contract_fields() -> None:
    reply = '{"subject": "Jazz Night — 1 Aug", "bodyHtml": "<p>Join us at The Old Mill.</p>"}'
    with use_provider(_JsonProvider(reply)):
        asset = await EmailGenerator().generate(JAZZ, Options())
    assert isinstance(asset, EmailAsset)
    assert asset.status == "ok"
    assert asset.subject == "Jazz Night — 1 Aug"
    assert asset.bodyHtml is not None
    assert "{{unsubscribe}}" in asset.bodyHtml
    assert "<p>Join us at The Old Mill.</p>" in asset.bodyHtml
    assert_parseable_html(asset.bodyHtml)


@pytest.mark.asyncio
async def test_generate_raises_on_unparseable_reply() -> None:
    with use_provider(_JsonProvider("sorry, I cannot help")):
        with pytest.raises(ValueError):
            await EmailGenerator().generate(JAZZ, Options())
