"""Unit tests for brand-voice resolution (FR-8) — passthrough + graceful URL degradation."""

from __future__ import annotations

import httpx
import pytest

from promokit import brandvoice


def test_pasted_text_passes_through_unchanged() -> None:
    examples = ["We throw the best parties in town!", "Come as you are."]
    assert brandvoice.resolve_brand_voice(examples) == examples


def _response(url: str, status: int, text: str) -> httpx.Response:
    return httpx.Response(status, text=text, request=httpx.Request("GET", url))


def test_url_is_fetched_and_reduced_to_text(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kwargs: object) -> httpx.Response:
        html = "<html><body><h1>Hello</h1><p>World  of   voice</p></body></html>"
        return _response(url, 200, html)

    monkeypatch.setattr(brandvoice.httpx, "get", fake_get)
    result = brandvoice.resolve_brand_voice(["https://example.org/post"])
    assert result == ["Hello World of voice"]


def test_unreachable_url_is_skipped_not_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(brandvoice.httpx, "get", fake_get)
    result = brandvoice.resolve_brand_voice(["pasted post", "https://down.example/x"])
    assert result == ["pasted post"]  # the failed URL is dropped, base path survives


def test_empty_fetch_result_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(brandvoice.httpx, "get", lambda url, **kw: _response(url, 200, "  "))
    assert brandvoice.resolve_brand_voice(["https://example.org/blank"]) == []
