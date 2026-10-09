"""Frozen shared contracts for promo-kit (architecture §5).

These Pydantic v2 models are the request/response schema every phase compiles against.
They are FROZEN after Phase 1 — later phases read them, none edit them. Field names mirror
the camelCase JSON in architecture §5 so request parsing and response serialisation both use
the documented wire shape without alias juggling.

The one deliberate change since: the request models are now **length-bounded** and ``platforms``
is an **allowlist**, satisfying architecture §10's "validated and length-bounded before prompting"
(production checklist blocker 4). The numbers come from ``Settings``, read once at import — they
are deployment configuration, not per-request state. A violation is caught by FastAPI's
``RequestValidationError`` handler and returned as the structured ``400`` (EV-6, FR-10).
"""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field

from promokit.config import get_settings

_LIMITS = get_settings()

# --- Bounded field types --------------------------------------------------------------------
# Every cap sits well above the golden set's maxima so no golden event is truncated and no
# cassette key changes — asserted in tests/unit/test_schemas.py against the frozen set.

Title = Annotated[str, Field(max_length=_LIMITS.max_title_chars)]
Description = Annotated[str, Field(max_length=_LIMITS.max_description_chars)]
ShortField = Annotated[str, Field(max_length=_LIMITS.max_short_field_chars)]
Hint = Annotated[str, Field(max_length=_LIMITS.max_hint_chars)]

# The supported platforms (FR-2). An allowlist, not a free-form list: `social.limit_for()` falls
# back to a permissive limit for unknown names, so an arbitrary string was both an unbounded
# caption and one more LLM call per entry. Adding a platform is a contract change here, made
# alongside the generator that knows its limits — it is deliberately not configurable.
SUPPORTED_PLATFORMS: tuple[str, ...] = ("instagram", "x")


def _only_supported_platforms(platforms: list[str]) -> list[str]:
    unsupported = [name for name in platforms if name not in SUPPORTED_PLATFORMS]
    if unsupported:
        raise ValueError(
            f"unsupported platform(s) {', '.join(repr(name) for name in unsupported)}; "
            f"supported: {', '.join(SUPPORTED_PLATFORMS)}"
        )
    return platforms


Platforms = Annotated[
    list[str],
    Field(max_length=_LIMITS.max_platforms),
    AfterValidator(_only_supported_platforms),
]
BrandVoiceExamples = Annotated[
    list[Annotated[str, Field(max_length=_LIMITS.max_brand_voice_chars)]],
    Field(max_length=_LIMITS.max_brand_voice_examples),
]

# --- Request models -------------------------------------------------------------------------


class EventIn(BaseModel):
    """Event details supplied by the host. Only title + description are required (FR-1, EV-6)."""

    title: Title
    description: Description
    imageUrl: ShortField | None = None
    category: ShortField | None = None
    eventDate: ShortField | None = None  # ISO 8601 string
    venue: ShortField | None = None
    price: ShortField | None = None
    ticketUrl: ShortField | None = None  # where to buy a ticket; goes to JSON-LD `offers.url`


class Options(BaseModel):
    """Per-request generation options (NFR-3)."""

    platforms: Platforms = Field(default_factory=lambda: list(SUPPORTED_PLATFORMS))
    brandVoiceExamples: BrandVoiceExamples = Field(default_factory=list)


class PromoKitRequest(BaseModel):
    """Body of ``POST /promokit``."""

    event: EventIn
    options: Options = Field(default_factory=Options)


class RegenerateOptions(BaseModel):
    """Options for ``POST /promokit/regenerate`` — adds the steering ``tweakHint`` (FR-7)."""

    tweakHint: Hint | None = None
    platforms: Platforms = Field(default_factory=lambda: list(SUPPORTED_PLATFORMS))
    brandVoiceExamples: BrandVoiceExamples = Field(default_factory=list)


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
