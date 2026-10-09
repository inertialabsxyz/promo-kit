"""Application settings (NFR-3, requirements §12).

Everything swappable — provider/model, temperature, timeouts, platform list, template dir —
is configuration loaded from the environment, not hard-coded. Secret values use ``SecretStr``
so they are masked in logs and reprs (NFR-6): provider keys are server-side only and never
echoed.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Config for one promo-kit instance. Read from ``PROMOKIT_*`` env vars (and an optional
    ``.env``)."""

    model_config = SettingsConfigDict(
        env_prefix="PROMOKIT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM provider selection (NFR-3). "anthropic" is the default real provider; "cassette" replays
    # recorded responses offline; "stub" returns trivial fixed text for shape-only tests.
    provider: str = "anthropic"
    # Pinned to a model that accepts an explicit `temperature`. Sonnet 5 / Opus 4.8 / Fable 5
    # reject any non-default temperature with a 400, which would break the fixed-temperature
    # determinism approach (requirements §12); Sonnet 4.6 is Sonnet-tier and accepts it.
    model: str = "claude-sonnet-4-6"
    temperature: float = 0.0  # low/fixed for reproducible evals (requirements §12)
    # Must hold the social generator's largest reply: three Instagram captions in one JSON object,
    # each allowed up to 2,200 characters (FR-2/EV-2). At 1024 the model was cut off mid-caption
    # and the reply failed to parse — a ceiling, not a target, so short replies cost no more.
    max_tokens: int = 4096
    # Retry budget for provider errors (429/5xx/connection), bounded to fit inside
    # `asset_timeout_seconds` (architecture §11). One retry, not the SDK's default of two: a full
    # completion costs up to 25.7s, so two full attempts fit in no sane synchronous budget, while
    # retryable errors fail fast (~2s + backoff) and leave room for one real attempt.
    provider_max_retries: int = 1
    # Per-attempt request timeout. Above the slowest measured completion (25.7s) and below
    # `asset_timeout_seconds`, so a hung attempt cannot consume the whole per-asset budget — the
    # SDK's own default is 600s, thirty times the budget it is supposed to fit inside.
    provider_timeout_seconds: float = 35.0

    # Secrets — masked in logs/reprs (NFR-6).
    anthropic_api_key: SecretStr = SecretStr("")  # provider key, server-side only
    api_key: SecretStr = SecretStr("")  # server auth key clients present in Authorization

    # Orchestration.
    # Per-generator timeout (FR-9, NFR-2). Measured, not estimated — see `docs/latency-baseline.md`:
    # the slowest single provider call was 25.7s and social projects to a 21.1s median even after
    # its platform calls go concurrent, so the original 20.0 failed every sampled live request.
    asset_timeout_seconds: float = 45.0
    platforms: list[str] = Field(default_factory=lambda: ["instagram", "x"])

    # Input bounds (architecture §10: input is "validated and length-bounded before prompting").
    # `schemas.py` reads these to build the request contract's constraints, so a violation surfaces
    # as the structured 400, never a 500 (EV-6, FR-10). Every cap sits well above the golden set's
    # maxima (title 133, description 517) so no golden event is truncated and no cassette key
    # changes — `tests/unit/test_schemas.py` proves it against the frozen set.
    max_title_chars: int = 300
    max_description_chars: int = 5000
    # Short optional fields: category, eventDate, venue, price, imageUrl, ticketUrl. Sized for a
    # long URL, the only kind of value here that legitimately runs past a couple of hundred
    # characters.
    max_short_field_chars: int = 512
    max_hint_chars: int = 500  # regenerate's steering hint (FR-7)
    # Each URL entry is a separate outbound fetch, so the count is an amplification vector.
    max_brand_voice_examples: int = 10
    # Ceiling on one brand-voice snippet, pasted or fetched — few-shot examples are posts, not
    # documents, and everything here is pasted verbatim into a prompt at the service's cost.
    max_brand_voice_chars: int = 5000
    # `platforms` is an allowlist of exactly the two supported values (FR-2); the cap stops a
    # request repeating them to fan out to N LLM calls.
    max_platforms: int = 2

    # Brand-voice link fetching (FR-8 enrichment, and the SSRF half of architecture §10).
    brand_voice_fetch_timeout_seconds: float = 5.0
    brand_voice_max_bytes: int = 1_000_000  # 1MB of HTML is far more than a post needs
    # Private, loopback and link-local hosts are blocked by default: a caller-supplied URL must not
    # be able to reach cloud metadata or an internal address. Only relax this on a trusted network.
    brand_voice_allow_private_hosts: bool = False

    # Poster hero image (FR-3, and the size half of architecture §10's untrusted-input rule).
    # `event.imageUrl` shares brand-voice's scheme/address policy but not its byte cap: a
    # brand-voice example is a post, so 1MB is generous, whereas a 1080x1350 photographic hero is
    # routinely 1-3MB and would be rejected by it. 8MB clears a real hero several times over while
    # still stopping a caller pointing the renderer at an arbitrarily large file.
    poster_image_max_bytes: int = 8_000_000

    # Concurrency & memory — decided once here, per the production checklist's critical path.
    # Chromium is ~300MB resident per concurrent render (architecture §9), so this bound is what
    # keeps the container's peak memory a function of config rather than of caller behaviour.
    max_concurrent_renders: int = 2  # read by the browser lifecycle (Phase 2b)
    rate_limit_per_minute: int = 60  # per API key, at the edge (Phase 2d)

    # Observability (NFR-4, NFR-5) — read by the logging setup (Phase 2c).
    log_level: str = "INFO"
    log_json: bool = True  # structured JSON lines in production; set False for readable local logs

    # Asset resources. Both are resolved relative to the service's working directory when they
    # exist, so the container points them at its own `/app/templates/...`; the repo-layout fallback
    # in each generator only serves tests and `uv run` from a checkout.
    poster_template_dir: Path = Path("templates/poster")
    email_template_dir: Path = Path("templates/email")
    cassette_dir: Path = Path("tests/eval/cassettes")


@lru_cache
def get_settings() -> Settings:
    """FastAPI dependency: a process-wide cached ``Settings``. Tests override this."""
    return Settings()
