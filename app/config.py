"""Runtime configuration, read once from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
DEFAULT_MATCH_THRESHOLD = 0.45
DEFAULT_MAX_VERIFICATION_ATTEMPTS = 3
DEFAULT_RATE_LIMIT_PER_MINUTE = 30


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """All tunable settings. Invalid numbers in the environment fall back to the defaults."""

    gemini_api_key: str | None
    gemini_model: str = DEFAULT_MODEL
    storage_backend: str = "memory"  # "memory" or "firestore"
    gcp_project: str | None = None
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    match_threshold: float = DEFAULT_MATCH_THRESHOLD
    max_verification_attempts: int = DEFAULT_MAX_VERIFICATION_ATTEMPTS
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE

    @property
    def ai_enabled(self) -> bool:
        """True when a Gemini API key is configured."""
        return bool(self.gemini_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Read settings from the environment once per process."""
    return Settings(
        gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
        gemini_model=os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
        storage_backend=os.environ.get("STORAGE_BACKEND", "memory").lower(),
        gcp_project=os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
        max_upload_bytes=_int("MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES),
        match_threshold=_float("MATCH_THRESHOLD", DEFAULT_MATCH_THRESHOLD),
        max_verification_attempts=_int("MAX_VERIFICATION_ATTEMPTS", DEFAULT_MAX_VERIFICATION_ATTEMPTS),
        rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", DEFAULT_RATE_LIMIT_PER_MINUTE),
    )
