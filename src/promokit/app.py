"""FastAPI app (architecture §5, §6 synchronous mode).

``POST /promokit`` always returns ``200`` with the assembled kit (per-asset errors inline).
``POST /promokit/regenerate`` returns the single regenerated asset. Validation errors become a
structured ``400`` ``{error, details}`` — never a ``500`` (EV-6, FR-10); missing/invalid auth is
``401``. The provider is wired via dependency injection so tests can inject a ``StubLLMProvider``.

This module was frozen for the parallel phases: the browser lifecycle (Phase 2b), observability
(Phase 2c) and rate limiting (Phase 2d) were all wired here against inert stubs — a lifespan
calling the browser hooks, a middleware calling the observability hooks, and a rate-limit
dependency on both POST routes — so each phase implemented only its own module and none needed to
edit this file. **The freeze ended with the integration phase**, whose one change was to pass the
inbound ``X-Request-ID`` header into ``new_correlation_id``: Phase 2c implemented and tested the
argument, but could not reach the request headers from behind the frozen zero-argument call.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from promokit import browser, observability
from promokit.auth import require_api_key
from promokit.config import Settings, get_settings
from promokit.orchestrator import build_promo_kit, regenerate
from promokit.providers import get_llm_provider
from promokit.providers.llm import LLMProvider
from promokit.ratelimit import enforce_rate_limit
from promokit.schemas import (
    AssetResult,
    ErrorResponse,
    PromoKitRequest,
    PromoKitResponse,
    RegenerateRequest,
)


def get_provider(settings: Annotated[Settings, Depends(get_settings)]) -> LLMProvider:
    """FastAPI dependency: the request's LLM provider, selected by config. Tests override this."""
    return get_llm_provider(settings)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Process-lifetime setup: logging configuration and the shared browser (Phases 2b/2c)."""
    settings = get_settings()
    observability.configure_logging(settings)
    await browser.start_browser(settings)
    try:
        yield
    finally:
        await browser.stop_browser()


def create_app() -> FastAPI:
    app = FastAPI(title="promo-kit", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def _observability_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # One correlation id per request, carried on request.state so downstream code can tie its
        # own log lines to this request (NFR-4, architecture §11). A well-formed inbound
        # `X-Request-ID` is adopted so the host's own trace spans both services; the header is
        # untrusted input and is bounded and charset-checked by `new_correlation_id`.
        correlation_id = observability.new_correlation_id(
            request.headers.get(observability.REQUEST_ID_HEADER)
        )
        request.state.correlation_id = correlation_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # An unhandled error is the one request that most needs a log line, so it is recorded
            # before it propagates to the server error handler.
            observability.log_request(
                correlation_id=correlation_id,
                method=request.method,
                path=request.url.path,
                status_code=500,
                duration_seconds=time.perf_counter() - started,
            )
            raise
        observability.log_request(
            correlation_id=correlation_id,
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_seconds=time.perf_counter() - started,
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Malformed/incomplete input → structured 400, never a 500 (EV-6, FR-10).
        body = ErrorResponse(error="validation_error", details=jsonable_encoder(exc.errors()))
        return JSONResponse(status_code=400, content=body.model_dump())

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/promokit", response_model=PromoKitResponse)
    async def promokit(
        request: PromoKitRequest,
        provider: Annotated[LLMProvider, Depends(get_provider)],
        _auth: Annotated[None, Depends(require_api_key)],
        _rate_limit: Annotated[None, Depends(enforce_rate_limit)],
    ) -> PromoKitResponse:
        return await build_promo_kit(request, provider)

    @app.post("/promokit/regenerate", response_model=None)
    async def promokit_regenerate(
        request: RegenerateRequest,
        provider: Annotated[LLMProvider, Depends(get_provider)],
        _auth: Annotated[None, Depends(require_api_key)],
        _rate_limit: Annotated[None, Depends(enforce_rate_limit)],
    ) -> AssetResult:
        return await regenerate(request, provider)

    return app


app = create_app()
