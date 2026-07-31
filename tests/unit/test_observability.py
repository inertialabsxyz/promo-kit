"""Unit tests for structured logging, correlation ids and token accounting (NFR-4/5/6, EV-14).

Assertions are on structured fields, not rendered strings, except where the rendered line *is* the
thing under test: the secret-redaction tests deliberately drive the full configured processor
chain, because a redactor that only works when the test bypasses the renderer proves nothing.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import structlog
from pydantic import SecretStr
from structlog.testing import capture_logs

from promokit import observability
from promokit.config import Settings
from promokit.observability import (
    REDACTED,
    TokenUsage,
    asset_token_scope,
    configure_logging,
    current_correlation_id,
    log_asset,
    log_request,
    make_secret_redactor,
    new_correlation_id,
    record_tokens,
    scrub_free_text,
)

PROVIDER_KEY = "sk-ant-secret-provider-key"
CLIENT_KEY = "client-side-secret-api-key"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        anthropic_api_key=SecretStr(PROVIDER_KEY),
        api_key=SecretStr(CLIENT_KEY),
        log_level="DEBUG",
        log_json=True,
    )


@pytest.fixture(autouse=True)
def _reset_logging() -> Any:
    """Leave structlog's global configuration as the suite found it."""
    yield
    structlog.reset_defaults()


# --- Correlation id (NFR-4, architecture §11) -------------------------------------------------


def test_correlation_id_is_generated_and_unique() -> None:
    assert new_correlation_id() != new_correlation_id()


def test_correlation_id_is_readable_without_being_passed_around() -> None:
    # The orchestrator has no request object, so it must reach the id through the ContextVar.
    correlation_id = new_correlation_id()
    assert current_correlation_id() == correlation_id


def test_inbound_request_id_is_honoured() -> None:
    assert new_correlation_id("host-trace-42") == "host-trace-42"


@pytest.mark.parametrize(
    "inbound",
    ["", "   ", None, "has spaces", "x" * 129, "newline\ninjected", "semi;colon"],
)
def test_malformed_inbound_request_id_is_replaced_not_trusted(inbound: str | None) -> None:
    # An inbound header is untrusted input (architecture §10) — a bad one yields a generated id.
    generated = new_correlation_id(inbound)
    assert generated
    assert generated != inbound


def test_correlation_id_ties_request_and_asset_lines_together() -> None:
    correlation_id = new_correlation_id()
    with capture_logs() as entries:
        log_asset(correlation_id=correlation_id, asset="social", status="ok", duration_seconds=0.1)
        log_request(
            correlation_id=correlation_id,
            method="POST",
            path="/promokit",
            status_code=200,
            duration_seconds=0.5,
        )
    assert [entry["correlation_id"] for entry in entries] == [correlation_id, correlation_id]


# --- Request and asset events (NFR-4) ---------------------------------------------------------


def test_request_event_carries_method_path_status_and_duration() -> None:
    new_correlation_id()
    with capture_logs() as entries:
        log_request(
            correlation_id="cid",
            method="POST",
            path="/promokit",
            status_code=200,
            duration_seconds=1.25,
        )
    (entry,) = entries
    assert entry["event"] == "request"
    assert entry["method"] == "POST"
    assert entry["path"] == "/promokit"
    assert entry["status_code"] == 200
    assert entry["duration_ms"] == 1250.0


def test_server_error_request_logs_at_error_level() -> None:
    with capture_logs() as entries:
        log_request(
            correlation_id="cid",
            method="POST",
            path="/promokit",
            status_code=500,
            duration_seconds=0.1,
        )
    assert entries[0]["log_level"] == "error"


def test_asset_event_carries_name_outcome_duration_and_tokens() -> None:
    with capture_logs() as entries:
        log_asset(
            correlation_id="cid",
            asset="social",
            status="ok",
            duration_seconds=2.0,
            input_tokens=110,
            output_tokens=42,
        )
    (entry,) = entries
    assert entry["event"] == "asset"
    assert entry["asset"] == "social"
    assert entry["status"] == "ok"
    assert entry["duration_ms"] == 2000.0
    assert entry["input_tokens"] == 110
    assert entry["output_tokens"] == 42
    assert entry["log_level"] == "info"


def test_failed_asset_logs_at_warning_with_the_exception_type_and_message() -> None:
    with capture_logs() as entries:
        log_asset(
            correlation_id="cid",
            asset="email",
            status="error",
            duration_seconds=0.3,
            error_type="ValueError",
            error_message="model reply was not JSON",
        )
    (entry,) = entries
    assert entry["log_level"] == "warning"
    assert entry["status"] == "error"
    assert entry["error_type"] == "ValueError"
    assert entry["error_message"] == "model reply was not JSON"


def test_error_message_is_length_bounded() -> None:
    # An exception message can echo prompt content back into the log, so it is bounded (§10).
    with capture_logs() as entries:
        log_asset(
            correlation_id="cid",
            asset="social",
            status="error",
            duration_seconds=0.1,
            error_type="ValueError",
            error_message="x" * 5000,
        )
    assert len(entries[0]["error_message"]) < 5000


# --- Token accounting (NFR-5, EV-14) ----------------------------------------------------------


def test_tokens_recorded_in_an_asset_scope_reach_the_request_total() -> None:
    new_correlation_id()
    with asset_token_scope() as social:
        record_tokens(100, 20)
        record_tokens(50, 10)
    with asset_token_scope() as email:
        record_tokens(7, 3)

    assert (social.input_tokens, social.output_tokens) == (150, 30)
    assert (email.input_tokens, email.output_tokens) == (7, 3)

    with capture_logs() as entries:
        log_request(
            correlation_id="cid",
            method="POST",
            path="/promokit",
            status_code=200,
            duration_seconds=1.0,
        )
    assert entries[0]["input_tokens"] == 157
    assert entries[0]["output_tokens"] == 33


def test_asset_scopes_do_not_leak_into_each_other() -> None:
    new_correlation_id()
    with asset_token_scope() as first:
        record_tokens(10, 1)
    with asset_token_scope() as second:
        record_tokens(20, 2)
    assert first.input_tokens == 10
    assert second.input_tokens == 20


def test_recording_tokens_outside_a_request_is_a_no_op() -> None:
    # Generators are reachable from tests and scripts; accounting must never be the thing that
    # raises.
    observability._token_usage.set(None)
    record_tokens(10, 10)


def test_token_usage_chains_to_its_parent() -> None:
    parent = TokenUsage()
    TokenUsage(parent=parent).add(5, 6)
    assert (parent.input_tokens, parent.output_tokens) == (5, 6)


# --- Free-text scrubbing (architecture §10) ---------------------------------------------------


def test_free_text_is_replaced_by_its_length() -> None:
    scrubbed = scrub_free_text(None, "info", {"event": "asset", "description": "Live jazz."})
    assert "description" not in scrubbed
    assert scrubbed["description_chars"] == 10
    assert scrubbed["event"] == "asset"


@pytest.mark.parametrize("key", ["title", "description", "brand_voice", "system", "user"])
def test_every_free_text_key_is_scrubbed(key: str) -> None:
    assert key not in scrub_free_text(None, "info", {key: "sensitive prose"})


def test_event_free_text_never_survives_the_configured_chain(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    structlog.get_logger("promokit").info(
        "asset",
        asset="social",
        title="Jazz Night at the Old Mill",
        description="An intimate evening of live jazz beside the river.",
    )
    out = capsys.readouterr().out
    assert "Old Mill" not in out
    assert "live jazz" not in out
    assert json.loads(out)["description_chars"] == len(
        "An intimate evening of live jazz beside the river."
    )


# --- Secrets never reach the logs (NFR-6) -----------------------------------------------------


def test_neither_api_key_appears_in_log_output(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    # The regression test for the one line nobody meant to write: even when a caller hands a key
    # straight to the logger, the configured chain must rewrite it (NFR-6).
    configure_logging(settings)
    structlog.get_logger("promokit").info(
        "request",
        provider_key=PROVIDER_KEY,
        authorization=f"Bearer {CLIENT_KEY}",
        note=f"failed with {PROVIDER_KEY} and {CLIENT_KEY}",
    )
    out = capsys.readouterr().out

    assert PROVIDER_KEY not in out
    assert CLIENT_KEY not in out
    assert out.count(REDACTED) >= 3


def test_settings_repr_does_not_leak_a_key_into_a_log(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)
    structlog.get_logger("promokit").info("startup", settings=repr(settings))
    out = capsys.readouterr().out
    assert PROVIDER_KEY not in out
    assert CLIENT_KEY not in out


def test_redactor_with_no_configured_keys_is_harmless() -> None:
    redact = make_secret_redactor(Settings(anthropic_api_key=SecretStr(""), api_key=SecretStr("")))
    assert redact(None, "info", {"event": "request", "note": "nothing to hide"}) == {
        "event": "request",
        "note": "nothing to hide",
    }


# --- Configuration (NFR-4) --------------------------------------------------------------------


def test_log_json_false_renders_human_readable_output(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(Settings(log_json=False, log_level="INFO"))
    structlog.get_logger("promokit").info("request", status_code=200)
    out = capsys.readouterr().out
    assert "status_code" in out
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)


def test_log_level_filters_below_the_configured_threshold(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(Settings(log_level="WARNING", log_json=True))
    logger = structlog.get_logger("promokit")
    logger.info("request", status_code=200)
    logger.warning("asset", status="error")
    out = capsys.readouterr().out
    assert "request" not in out
    assert "asset" in out
