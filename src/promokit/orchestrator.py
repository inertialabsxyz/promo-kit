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
from datetime import UTC, datetime
from typing import TypeVar

from promokit.config import Settings, get_settings
from promokit.generators.base import REGISTRY
from promokit.providers.context import use_provider
from promokit.providers.llm import LLMProvider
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


def _error_asset(name: str, exc: BaseException) -> AssetResult:
    """Build the typed ``status="error"`` asset for ``name`` (fail-soft, FR-9)."""
    if isinstance(exc, asyncio.TimeoutError):
        message = "generator timed out"
    else:
        message = str(exc) or exc.__class__.__name__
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
    """Run one generator under a timeout; convert any failure into its error asset (fail-soft)."""
    generator = REGISTRY[name]
    try:
        return await asyncio.wait_for(generator.generate(event, options, hint), timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - fail-soft: any generator error becomes status:error
        return _error_asset(name, exc)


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

    with use_provider(provider):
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
    with use_provider(provider):
        return await _run_generator(
            request.asset,
            request.event,
            options,
            request.options.tweakHint,
            settings.asset_timeout_seconds,
        )
