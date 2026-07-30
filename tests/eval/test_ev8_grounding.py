"""EV-8 — Fact grounding (D2).

The primary trust check for a small brand: structured input facts (date/time, price, venue, names)
appear **verbatim** in the output, and no factual values are invented. A wrong price or date on a
poster is the failure mode that costs the centre real money, so this eval covers all four assets.

It asserts in two directions, each against the asset that can actually be held to it:

* **Verbatim presence** — wherever deterministic code places a fact, the *exact* input string must
  come out: landing JSON-LD ``name``/``startDate``/``location``/``offers``, the landing body copy,
  the poster's interpolated title and date, and the title the email template injects. These are
  contractual placements, so an exact-match assertion is objective rather than a heuristic.
* **No invention** — across every generated string, including LLM-authored social and email copy,
  each money amount, calendar year, and ISO date that appears must also appear in the event's
  supplied facts. Anything else is a value the model made up. The negative space is checked too:
  with no ``eventDate``/``venue``/``price``/``imageUrl`` supplied, no ``startDate``/``location``/
  ``offers``/``image`` may appear, and the poster grows no date block.

The deterministic half (landing, poster) needs no provider and runs fully offline. The LLM half
(social, email) replays committed cassettes, so it is RED until Phase 2a's and Phase 2b's
cassettes are recorded under ``tests/eval/cassettes/<asset>/``. A missing cassette is the intended
prompt-drift signal (requirements §12), not a reason to weaken the eval.

Runs under ``make test-eval`` (the pre-PR gate), never under ``make check``.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
from pathlib import Path
from typing import Any

import pytest

from conftest import KitCassetteProvider
from promokit.generators.email import EmailGenerator
from promokit.generators.landing import LandingGenerator
from promokit.generators.poster import build_poster_html
from promokit.generators.social import SocialGenerator
from promokit.providers.context import use_provider
from promokit.schemas import EventIn, Options

GOLDEN_PATH = Path(__file__).parent / "golden" / "events.json"
GOLDEN: list[dict[str, Any]] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
GOLDEN_IDS = [record["id"] for record in GOLDEN]

PLATFORMS = ["instagram", "x"]

# Classes of value a model could plausibly fabricate and that a reader would act on.
# A money amount must end on a digit: the inner group keeps thousands separators (£1,500) while
# refusing to swallow sentence punctuation, so "tickets are £5, doors at 7" yields "£5", not "£5,".
_MONEY_RE = re.compile(r"[£€$]\s?\d(?:[\d,]*\d)?(?:\.\d{1,2})?")
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_TAG_RE = re.compile(r"<[^>]+>")


def _normalise(text: str) -> str:
    """Collapse the only formatting difference that is not a factual one: ``£ 15`` vs ``£15``."""
    return re.sub(r"([£€$])\s+", r"\1", text)


def _grounding_corpus(event_data: dict[str, Any]) -> str:
    """Every fact the host actually supplied — the only values output is allowed to contain."""
    return _normalise(" ".join(str(value) for value in event_data.values() if value))


def _visible_text(markup: str) -> str:
    """Reader-visible text of an HTML fragment. Drops tags, so CSS lengths and hex colours in
    style attributes never masquerade as event facts."""
    return html.unescape(_TAG_RE.sub(" ", markup))


def _assert_invents_nothing(text: str, corpus: str, where: str) -> None:
    """Every money amount, year, and ISO date in ``text`` must trace back to a supplied fact."""
    candidate = _normalise(text)
    for pattern, kind in ((_MONEY_RE, "price"), (_YEAR_RE, "year"), (_ISO_DATE_RE, "date")):
        for match in pattern.findall(candidate):
            assert match in corpus, f"{where}: invented {kind} {match!r} is not an input fact"


# --- Deterministic assets: landing + poster ---------------------------------------------------


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_ev8_landing_is_grounded_verbatim(record: dict[str, Any]) -> None:
    event_data = record["event"]
    where = record["id"]
    corpus = _grounding_corpus(event_data)
    asset = asyncio.run(LandingGenerator().generate(EventIn(**event_data), Options()))

    assert asset.status == "ok"
    assert asset.jsonLd is not None and asset.bodyHtml is not None

    json_ld = asset.jsonLd
    # Names, dates, venues, prices and the image pass through byte-for-byte, or not at all.
    assert json_ld["name"] == event_data["title"], f"{where}: JSON-LD name is not the input title"
    for field, path in (
        ("eventDate", ("startDate",)),
        ("venue", ("location", "name")),
        ("price", ("offers", "price")),
        ("imageUrl", ("image",)),
    ):
        supplied = event_data.get(field)
        if supplied:
            value: Any = json_ld
            for key in path:
                value = value[key]
            assert value == supplied, f"{where}: JSON-LD {'.'.join(path)} != input {field}"
        else:
            assert path[0] not in json_ld, f"{where}: invented {path[0]} with no input {field}"

    # Body copy carries the title and description verbatim (HTML-escaped, nothing reworded).
    assert html.escape(event_data["title"].strip()) in asset.bodyHtml, f"{where}: title reworded"
    assert html.escape(event_data["description"].strip()) in asset.bodyHtml, (
        f"{where}: description was altered rather than passed through"
    )

    for field in ("metaTitle", "metaDescription", "bodyHtml"):
        _assert_invents_nothing(_visible_text(getattr(asset, field)), corpus, f"{where}/{field}")


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_ev8_poster_is_grounded_verbatim(record: dict[str, Any]) -> None:
    event_data = record["event"]
    where = record["id"]
    markup = build_poster_html(EventIn(**event_data))

    assert html.escape(event_data["title"]) in markup, f"{where}: poster title is not the input"

    # A date region exists exactly when a date was supplied, and shows that date's real year.
    if event_data.get("eventDate"):
        assert 'class="poster__date"' in markup, f"{where}: supplied date is missing"
        year = event_data["eventDate"][:4]
        assert year in markup, f"{where}: poster date does not carry the input year {year}"
    else:
        assert 'class="poster__date"' not in markup, f"{where}: invented a date block"

    # Likewise the hero image — never a stand-in for one the host did not supply.
    if event_data.get("imageUrl"):
        assert html.escape(event_data["imageUrl"], quote=True) in markup, f"{where}: image altered"
    else:
        assert "<img" not in markup, f"{where}: invented an image"


# --- LLM-authored assets: social + email ------------------------------------------------------


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_ev8_social_copy_invents_no_facts(
    kit_cassette_provider: KitCassetteProvider, record: dict[str, Any]
) -> None:
    event_data = record["event"]
    where = record["id"]
    corpus = _grounding_corpus(event_data)

    async def run() -> Any:
        with use_provider(kit_cassette_provider):
            return await SocialGenerator().generate(
                EventIn(**event_data), Options(platforms=PLATFORMS)
            )

    asset = asyncio.run(run())
    assert asset.status == "ok", f"{where}: {asset.message!r}"
    for variant in asset.variants:
        _assert_invents_nothing(
            variant.text, corpus, f"{where}/social/{variant.platform}/{variant.variant}"
        )


@pytest.mark.parametrize("record", GOLDEN, ids=GOLDEN_IDS)
def test_ev8_email_is_grounded_and_invents_no_facts(
    kit_cassette_provider: KitCassetteProvider, record: dict[str, Any]
) -> None:
    event_data = record["event"]
    where = record["id"]
    corpus = _grounding_corpus(event_data)

    async def run() -> Any:
        with use_provider(kit_cassette_provider):
            return await EmailGenerator().generate(EventIn(**event_data), Options())

    asset = asyncio.run(run())
    assert asset.status == "ok", f"{where}: {asset.message!r}"
    assert asset.subject is not None and asset.bodyHtml is not None

    # The template injects the event title, so it must survive verbatim into the email.
    assert event_data["title"] in _visible_text(asset.bodyHtml), f"{where}: email lost the title"

    _assert_invents_nothing(asset.subject, corpus, f"{where}/email/subject")
    _assert_invents_nothing(_visible_text(asset.bodyHtml), corpus, f"{where}/email/body")
