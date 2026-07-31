"""Structured logging and request/asset events (NFR-4, NFR-5) — **Phase 2c stub**.

`structlog` is a declared dependency with zero usages in `src/`, `Completion` carries token counts
nothing reads, and architecture §11 requires every failure logged with a correlation id — so a
generator failing soft is currently invisible to everyone but the caller (production checklist
blocker 5). Phase 2c implements this module.

It is wired into `app.py`'s middleware **now**, so Phase 2c implements only this file and the
`orchestrator` call sites it owns, and never edits the app. Every function here is an inert no-op
that returns and logs nothing: both gates stay green at the phase boundary.
"""

from __future__ import annotations

from promokit.config import Settings


def configure_logging(settings: Settings) -> None:
    """Configure structured logging from ``log_level`` / ``log_json``, once at startup.

    Phase 2c stub — owner implements. Logs nothing today.
    """
    return None


def new_correlation_id() -> str:
    """The id tying one request's log lines together (NFR-4, architecture §11).

    Phase 2c stub — owner implements. Returns an empty id, so nothing downstream depends on a
    value that does not exist yet.
    """
    return ""


def log_request(
    *,
    correlation_id: str,
    method: str,
    path: str,
    status_code: int,
    duration_seconds: float,
) -> None:
    """One line per request (NFR-4).

    Phase 2c stub — owner implements. Event free-text must be scrubbed per architecture §10, and
    neither API key may ever be stringified into a log line (NFR-6).
    """
    return None


def log_asset(
    *,
    correlation_id: str,
    asset: str,
    status: str,
    duration_seconds: float,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    """One line per asset — name, outcome, duration and token usage (NFR-4, NFR-5, EV-14).

    Phase 2c stub — owner implements, and calls it from `orchestrator._run_generator`'s
    `except Exception`: the fail-soft path is the single most important place in the service to
    emit a log line, and it emits nothing today.
    """
    return None
