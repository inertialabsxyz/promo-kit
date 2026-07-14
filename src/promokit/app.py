"""FastAPI app (architecture §5, §6 synchronous mode).

``POST /promokit`` always returns ``200`` with the assembled kit (per-asset errors inline).
``POST /promokit/regenerate`` returns the single regenerated asset. Validation errors become a
structured ``400`` ``{error, details}`` — never a ``500`` (EV-6, FR-10); missing/invalid auth is
``401``. The provider is wired via dependency injection so tests can inject a ``StubLLMProvider``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from promokit.auth import require_api_key
from promokit.config import Settings, get_settings
from promokit.orchestrator import build_promo_kit, regenerate
from promokit.providers import get_llm_provider
from promokit.providers.llm import LLMProvider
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


def create_app() -> FastAPI:
    app = FastAPI(title="promo-kit", version="0.1.0")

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
        _: Annotated[None, Depends(require_api_key)],
    ) -> PromoKitResponse:
        return await build_promo_kit(request, provider)

    @app.post("/promokit/regenerate", response_model=None)
    async def promokit_regenerate(
        request: RegenerateRequest,
        provider: Annotated[LLMProvider, Depends(get_provider)],
        _: Annotated[None, Depends(require_api_key)],
    ) -> AssetResult:
        return await regenerate(request, provider)

    return app


app = create_app()
