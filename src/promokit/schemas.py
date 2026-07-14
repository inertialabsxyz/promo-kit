"""Frozen shared contracts for promo-kit (architecture §5).

These Pydantic v2 models are the request/response schema every phase compiles against.
They are FROZEN after Phase 1 — later phases read them, none edit them. Field names mirror
the camelCase JSON in architecture §5 so request parsing and response serialisation both use
the documented wire shape without alias juggling.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

# --- Request models -------------------------------------------------------------------------


class EventIn(BaseModel):
    """Event details supplied by the host. Only title + description are required (FR-1, EV-6)."""

    title: str
    description: str
    imageUrl: str | None = None
    category: str | None = None
    eventDate: str | None = None  # ISO 8601 string
    venue: str | None = None
    price: str | None = None


class Options(BaseModel):
    """Per-request generation options (NFR-3)."""

    platforms: list[str] = Field(default_factory=lambda: ["instagram", "x"])
    brandVoiceExamples: list[str] = Field(default_factory=list)


class PromoKitRequest(BaseModel):
    """Body of ``POST /promokit``."""

    event: EventIn
    options: Options = Field(default_factory=Options)


class RegenerateOptions(BaseModel):
    """Options for ``POST /promokit/regenerate`` — adds the steering ``tweakHint`` (FR-7)."""

    tweakHint: str | None = None
    platforms: list[str] = Field(default_factory=lambda: ["instagram", "x"])
    brandVoiceExamples: list[str] = Field(default_factory=list)


class RegenerateRequest(BaseModel):
    """Body of ``POST /promokit/regenerate`` (architecture §5 regenerate shape)."""

    asset: Literal["social", "poster", "landing", "email"]
    event: EventIn
    options: RegenerateOptions = Field(default_factory=RegenerateOptions)


# --- Per-asset result models ----------------------------------------------------------------
# Each carries its own status so one failing asset never sinks the request (fail-soft, FR-9).


class SocialVariant(BaseModel):
    variant: Literal["announce", "mid", "lastcall"]
    platform: str
    text: str


class SocialAsset(BaseModel):
    status: Literal["ok", "error"]
    variants: list[SocialVariant] = Field(default_factory=list)
    message: str | None = None


class PosterAsset(BaseModel):
    status: Literal["ok", "error"]
    imageUrl: str | None = None
    templateId: str | None = None
    message: str | None = None


class LandingAsset(BaseModel):
    status: Literal["ok", "error"]
    metaTitle: str | None = None
    metaDescription: str | None = None
    bodyHtml: str | None = None
    jsonLd: dict[str, Any] | None = None
    message: str | None = None


class EmailAsset(BaseModel):
    status: Literal["ok", "error"]
    subject: str | None = None
    bodyHtml: str | None = None
    message: str | None = None


# Union of every asset result — the generic return type of a generator (see generators/base.py).
AssetResult = SocialAsset | PosterAsset | LandingAsset | EmailAsset


class Assets(BaseModel):
    social: SocialAsset
    poster: PosterAsset
    landing: LandingAsset
    email: EmailAsset


class PromoKitResponse(BaseModel):
    """Body of a successful ``POST /promokit`` (always 200; per-asset errors inline)."""

    generatedAt: str  # ISO 8601 string
    assets: Assets


# --- Error envelope -------------------------------------------------------------------------


class ErrorResponse(BaseModel):
    """Structured 400 body for validation failures (EV-6, architecture §5). Never a 500."""

    error: str
    details: Any = None
