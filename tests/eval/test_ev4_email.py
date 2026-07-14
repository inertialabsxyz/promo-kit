"""EV-4 — Email contract (FR-5, NFR-7).

Over the golden set, replay the recorded email cassettes and assert every email carries a subject,
a parseable HTML body, and the ``{{unsubscribe}}`` placeholder the host/ESP fills at send time.

Cassettes are recorded once against the real provider and committed under
``tests/eval/cassettes/email/`` (see the phase brief). Recording is deferred to a machine with a
provider key, so this eval is RED until the cassettes land: replay is fully offline and a missing
cassette is a hard ``FileNotFoundError`` — the intended drift signal, not a silent skip
(requirements §12). The contract assertions are already in place and go green the moment the
cassettes are recorded and committed. This eval runs under ``make test-eval`` (the pre-PR gate),
never under ``make check``.
"""

from __future__ import annotations

import asyncio
import json
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

from promokit.config import Settings
from promokit.generators.email import EmailGenerator
from promokit.providers import use_provider
from promokit.providers.cassette import CassetteLLMProvider
from promokit.schemas import EmailAsset, EventIn, Options

_CASSETTE_DIR = Path(__file__).parent / "cassettes" / "email"


class _ParseCheck(HTMLParser):
    def error(self, message: str) -> None:  # pragma: no cover - HTMLParser rarely calls this
        raise ValueError(message)


def _assert_parseable_html(html: str) -> None:
    _ParseCheck().feed(html)


def _generate(event: EventIn) -> EmailAsset:
    settings = Settings()
    provider = CassetteLLMProvider(
        cassette_dir=_CASSETTE_DIR,
        model=settings.model,
        temperature=settings.temperature,
    )

    async def run() -> EmailAsset:
        with use_provider(provider):
            return await EmailGenerator().generate(event, Options())

    return asyncio.run(run())


def _golden_events() -> list[dict[str, Any]]:
    path = Path(__file__).parent / "golden" / "events.json"
    records: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return records


@pytest.mark.parametrize("record", _golden_events(), ids=lambda r: r["id"])
def test_email_contract_over_golden_set(record: dict[str, Any]) -> None:
    event = EventIn(**record["event"])
    asset = _generate(event)

    assert asset.status == "ok", f"{record['id']}: expected ok, got {asset.message!r}"
    assert asset.subject, f"{record['id']}: email must carry a non-empty subject"
    assert asset.bodyHtml, f"{record['id']}: email must carry an HTML body"
    _assert_parseable_html(asset.bodyHtml)
    assert "{{unsubscribe}}" in asset.bodyHtml, (
        f"{record['id']}: body must keep the unsubscribe placeholder for the host/ESP"
    )
