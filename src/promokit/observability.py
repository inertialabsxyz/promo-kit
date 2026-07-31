"""Structured logging, correlation ids and token accounting (NFR-4, NFR-5, NFR-6, EV-14).

One line per request and one per asset, emitted through ``structlog`` to stdout. Every line
carries the request's correlation id (architecture §11: "all failures logged with correlation
id"), so a generator that fails soft is traceable rather than silent — the failure mode the
production checklist's blocker 5 describes.

Two safety properties are enforced by the processor chain rather than by convention, because
convention is what leaks:

* **Free-text scrubbing** (architecture §10). Keys that carry the event's own prose — title,
  description, brand-voice snippets, prompt bodies — are replaced by their character count. The
  service logs ids, lengths, outcomes and counts; never the copy itself.
* **Secret redaction** (NFR-6). The provider key and the client API key are read once, at
  configuration time, into a redactor that rewrites any occurrence of either in a log value. They
  are ``SecretStr`` on ``Settings`` and are never deliberately logged; this is the backstop for
  the line nobody meant to write.

Token usage rides a ``ContextVar`` holding a mutable accumulator rather than a ``complete()``
parameter: the ``LLMProvider`` protocol is a frozen contract, and ``Generator.generate`` takes no
logging arguments. The accumulator is created per request and mutated in place, so the child tasks
``asyncio.gather`` spawns (which copy the context, and cannot write back to it) still aggregate
into the request's total.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import structlog
from structlog.typing import EventDict, Processor, WrappedLogger

from promokit.config import Settings

#: Inbound header honoured as the correlation id when a caller supplies one, so a host's own
#: request id ties its logs to ours.
REQUEST_ID_HEADER = "X-Request-ID"

REDACTED = "***"

#: An inbound id is untrusted input, so it is bounded and charset-restricted before it reaches a
#: log line (architecture §10); anything else is replaced by a generated id rather than rejected.
_CORRELATION_ID_PATTERN = re.compile(r"\A[A-Za-z0-9._:-]{1,128}\Z")

#: Event free-text and prompt bodies. Each is replaced by ``<key>_chars`` so volume stays
#: observable while the copy itself never reaches a log (architecture §10).
_FREE_TEXT_KEYS = frozenset(
    {
        "title",
        "description",
        "venue",
        "brand_voice",
        "brand_voice_examples",
        "prompt",
        "system",
        "user",
        "text",
        "body_html",
        "caption",
        "subject",
    }
)

#: An exception message can echo prompt content back, so it is bounded rather than trusted.
_MAX_ERROR_MESSAGE_CHARS = 300

_logger = structlog.get_logger("promokit")

_correlation_id: ContextVar[str] = ContextVar("promokit_correlation_id", default="")


@dataclass
class TokenUsage:
    """A mutable token accumulator (NFR-5, EV-14).

    ``parent`` chains an asset's accumulator to its request's, so one ``add`` from a provider call
    lands in both totals without the caller knowing which scope it is in.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    parent: TokenUsage | None = None

    def add(self, input_tokens: int, output_tokens: int) -> None:
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        if self.parent is not None:
            self.parent.add(input_tokens, output_tokens)


_token_usage: ContextVar[TokenUsage | None] = ContextVar("promokit_token_usage", default=None)


def scrub_free_text(_logger: WrappedLogger, _method_name: str, event_dict: EventDict) -> EventDict:
    """Replace any free-text field with its length (architecture §10)."""
    for key in list(event_dict):
        if key in _FREE_TEXT_KEYS:
            value = event_dict.pop(key)
            event_dict[f"{key}_chars"] = len(value) if isinstance(value, str) else 0
    return event_dict


def make_secret_redactor(settings: Settings) -> Processor:
    """Build a processor that rewrites either API key out of any log value (NFR-6).

    ``get_secret_value`` is called exactly here, to *learn what to hide*; the values live in the
    closure and are never emitted.
    """
    secrets = tuple(
        secret
        for secret in (
            settings.anthropic_api_key.get_secret_value(),
            settings.api_key.get_secret_value(),
        )
        if secret
    )

    def redact_secrets(
        _logger: WrappedLogger, _method_name: str, event_dict: EventDict
    ) -> EventDict:
        for key, value in event_dict.items():
            if not isinstance(value, str):
                continue
            for secret in secrets:
                if secret in value:
                    value = value.replace(secret, REDACTED)
            event_dict[key] = value
        return event_dict

    return redact_secrets


def _log_level(name: str) -> int:
    return logging.getLevelNamesMapping().get(name.upper(), logging.INFO)


def configure_logging(settings: Settings) -> None:
    """Configure structured logging from ``log_level`` / ``log_json``, once at startup."""
    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            scrub_free_text,
            make_secret_redactor(settings),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(_log_level(settings.log_level)),
        logger_factory=structlog.PrintLoggerFactory(),
        # Re-resolve configuration on every call so a later reconfigure (and structlog's own test
        # helpers) take effect on the module-level logger.
        cache_logger_on_first_use=False,
    )


def new_correlation_id(inbound: str | None = None) -> str:
    """Start a request's logging scope and return its correlation id (NFR-4, architecture §11).

    A well-formed inbound ``X-Request-ID`` is adopted so a host's trace spans both services;
    anything else yields a fresh id. Also installs this request's token accumulator, which the
    downstream generator tasks mutate in place and ``log_request`` reads back.
    """
    candidate = (inbound or "").strip()
    correlation_id = candidate if _CORRELATION_ID_PATTERN.match(candidate) else uuid.uuid4().hex
    _correlation_id.set(correlation_id)
    _token_usage.set(TokenUsage())
    return correlation_id


def current_correlation_id() -> str:
    """This request's correlation id, or ``""`` outside a request (NFR-4)."""
    return _correlation_id.get()


@contextmanager
def asset_token_scope() -> Iterator[TokenUsage]:
    """Scope token accounting to one asset, still aggregating into the request total (NFR-5)."""
    scoped = TokenUsage(parent=_token_usage.get())
    token = _token_usage.set(scoped)
    try:
        yield scoped
    finally:
        _token_usage.reset(token)


def record_tokens(input_tokens: int, output_tokens: int) -> None:
    """Add one provider call's usage to the innermost accumulator (NFR-5, EV-14)."""
    usage = _token_usage.get()
    if usage is not None:
        usage.add(input_tokens, output_tokens)


def log_request(
    *,
    correlation_id: str,
    method: str,
    path: str,
    status_code: int,
    duration_seconds: float,
) -> None:
    """One line per request (NFR-4), carrying the request's total token usage (NFR-5, EV-14)."""
    usage = _token_usage.get() or TokenUsage()
    log = _logger.error if status_code >= 500 else _logger.info
    log(
        "request",
        correlation_id=correlation_id,
        method=method,
        path=path,
        status_code=status_code,
        duration_ms=round(duration_seconds * 1000, 1),
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )


def log_asset(
    *,
    correlation_id: str,
    asset: str,
    status: str,
    duration_seconds: float,
    input_tokens: int = 0,
    output_tokens: int = 0,
    error_type: str | None = None,
    error_message: str | None = None,
) -> None:
    """One line per asset — name, outcome, duration, tokens (NFR-4, NFR-5, EV-14).

    A ``status="error"`` asset logs at ``warning`` with the exception type and message, because
    the fail-soft path is the one the caller can see and nobody else can (blocker 5).
    """
    fields = {
        "correlation_id": correlation_id,
        "asset": asset,
        "status": status,
        "duration_ms": round(duration_seconds * 1000, 1),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    if status == "error":
        _logger.warning(
            "asset",
            **fields,
            error_type=error_type or "",
            error_message=(error_message or "")[:_MAX_ERROR_MESSAGE_CHARS],
        )
    else:
        _logger.info("asset", **fields)
