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
    max_tokens: int = 1024

    # Secrets — masked in logs/reprs (NFR-6).
    anthropic_api_key: SecretStr = SecretStr("")  # provider key, server-side only
    api_key: SecretStr = SecretStr("")  # server auth key clients present in Authorization

    # Orchestration.
    asset_timeout_seconds: float = 20.0  # per-generator timeout (FR-9, NFR-2)
    platforms: list[str] = Field(default_factory=lambda: ["instagram", "x"])

    # Asset resources.
    poster_template_dir: Path = Path("templates/poster")
    cassette_dir: Path = Path("tests/eval/cassettes")


@lru_cache
def get_settings() -> Settings:
    """FastAPI dependency: a process-wide cached ``Settings``. Tests override this."""
    return Settings()
