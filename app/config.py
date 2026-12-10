"""Runtime configuration, read once from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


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
    gemini_api_key: str | None
    gemini_model: str
    storage_backend: str  # "memory" or "firestore"
    gcp_project: str | None
    max_upload_bytes: int
    match_threshold: float
    max_verification_attempts: int
    rate_limit_per_minute: int

    @property
    def ai_enabled(self) -> bool:
        return bool(self.gemini_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
        gemini_model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        storage_backend=os.environ.get("STORAGE_BACKEND", "memory").lower(),
        gcp_project=os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
        max_upload_bytes=_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024),
        match_threshold=_float("MATCH_THRESHOLD", 0.45),
        max_verification_attempts=_int("MAX_VERIFICATION_ATTEMPTS", 3),
        rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", 30),
    )
