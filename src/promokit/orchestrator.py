"""Orchestration: fan out to the four generators, fail-soft, assemble the kit (architecture §4/§11).

``build_promo_kit`` runs all four generators concurrently, each under its own timeout. A generator
that raises or times out becomes that asset's ``status="error"`` object; its siblings still return
and the overall response is always assembled (FR-9, EV-7). ``regenerate`` dispatches to a single
generator through the frozen ``REGISTRY``, folding the request's ``tweakHint`` in as the steering
``hint`` (FR-7). Both bind the request's provider for the duration of the call so generators can
reach it via ``providers.get_provider()``.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import TypeVar

from promokit.config import Settings, get_settings
from promokit.generators.base import REGISTRY
from promokit.observability import asset_token_scope, current_correlation_id, log_asset
from promokit.providers.context import use_provider
from promokit.providers.llm import LLMProvider, TokenAccountingProvider
from promokit.schemas import (
    AssetResult,
    Assets,
    EmailAsset,
    EventIn,
    LandingAsset,
    Options,
    PosterAsset,
    PromoKitRequest,
    PromoKitResponse,
    RegenerateRequest,
    SocialAsset,
)

_Asset = TypeVar("_Asset", bound=AssetResult)


def _failure_message(exc: BaseException) -> str:
    """The human-readable reason a generator failed, shared by the error asset and its log line."""
    if isinstance(exc, asyncio.TimeoutError):
        return "generator timed out"
    return str(exc) or exc.__class__.__name__


def _error_asset(name: str, exc: BaseException) -> AssetResult:
    """Build the typed ``status="error"`` asset for ``name`` (fail-soft, FR-9)."""
    message = _failure_message(exc)
    if name == "social":
        return SocialAsset(status="error", message=message)
    if name == "poster":
        return PosterAsset(status="error", message=message)
    if name == "landing":
        return LandingAsset(status="error", message=message)
    return EmailAsset(status="error", message=message)


async def _run_generator(
    name: str, event: EventIn, options: Options, hint: str | None, timeout: float
) -> AssetResult:
    """Run one generator under a timeout; convert any failure into its error asset (fail-soft).

    Both outcomes emit exactly one asset log line (NFR-4). The failure branch is the single most
    important line in the service: without it a generator failing soft is visible only to the
    caller, which is how a 100% error rate on one asset stays hidden (production checklist blocker
    5). It logs the failure and nothing else — the asset still becomes ``status="error"``, its
    siblings still return, and the response is still ``200`` (FR-9, EV-7).
    """
    generator = REGISTRY[name]
    correlation_id = current_correlation_id()
    started = time.perf_counter()
    with asset_token_scope() as usage:
        try:
            asset = await asyncio.wait_for(
                generator.generate(event, options, hint), timeout=timeout
            )
        except Exception as exc:  # noqa: BLE001 - fail-soft: any generator error becomes error
            log_asset(
                correlation_id=correlation_id,
                asset=name,
                status="error",
                duration_seconds=time.perf_counter() - started,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                # A timeout is an exhausted budget, a raise is a broken generator — they page
                # differently, so they are distinguishable without parsing the message.
                error_type="timeout"
                if isinstance(exc, asyncio.TimeoutError)
                else type(exc).__name__,
                error_message=_failure_message(exc),
            )
            return _error_asset(name, exc)
        log_asset(
            correlation_id=correlation_id,
            asset=name,
            status="ok",
            duration_seconds=time.perf_counter() - started,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        )
        return asset


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _expect(asset: AssetResult, model: type[_Asset]) -> _Asset:
    """Narrow a generator's union result to its concrete asset type for ``Assets`` assembly."""
    if not isinstance(asset, model):
        # Only fires if a generator returned the wrong asset type — a programming error.
        raise TypeError(f"expected {model.__name__}, got {type(asset).__name__}")
    return asset


async def build_promo_kit(
    request: PromoKitRequest,
    provider: LLMProvider,
    settings: Settings | None = None,
) -> PromoKitResponse:
    """Fan out to all four generators concurrently; assemble a kit that is always complete."""
    settings = settings or get_settings()
    timeout = settings.asset_timeout_seconds
    event, options = request.event, request.options

    # Wrapping here rather than in each provider counts every call once, whichever adapter is
    # bound (NFR-5, EV-14) — and leaves the frozen ``complete()`` signature alone.
    with use_provider(TokenAccountingProvider(provider)):
        social, poster, landing, email = await asyncio.gather(
            _run_generator("social", event, options, None, timeout),
            _run_generator("poster", event, options, None, timeout),
            _run_generator("landing", event, options, None, timeout),
            _run_generator("email", event, options, None, timeout),
        )

    assets = Assets(
        social=_expect(social, SocialAsset),
        poster=_expect(poster, PosterAsset),
        landing=_expect(landing, LandingAsset),
        email=_expect(email, EmailAsset),
    )
    return PromoKitResponse(generatedAt=_now_iso(), assets=assets)


async def regenerate(
    request: RegenerateRequest,
    provider: LLMProvider,
    settings: Settings | None = None,
) -> AssetResult:
    """Re-roll a single asset, folding ``tweakHint`` in as the steering hint (FR-7)."""
    settings = settings or get_settings()
    options = Options(
        platforms=request.options.platforms,
        brandVoiceExamples=request.options.brandVoiceExamples,
    )
    with use_provider(TokenAccountingProvider(provider)):
        return await _run_generator(
            request.asset,
            request.event,
            options,
            request.options.tweakHint,
            settings.asset_timeout_seconds,
        )
