"""Secrets, request hardening and upload checks."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
"""Pickup-code characters, without look-alikes such as 0/O and 1/I."""
PICKUP_CODE_LENGTH = 8
TOKEN_BYTES = 24

ONE_MINUTE_S = 60.0
LOCKOUT_WINDOW_S = 15 * 60.0
MAX_WRONG_SECRETS = 10
MAX_TRACKED_KEYS = 10_000
"""Above this many clients or targets, idle entries are dropped to bound memory."""

ONE_YEAR_S = 365 * 24 * 60 * 60
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
    "frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(self)",
    "Strict-Transport-Security": f"max-age={ONE_YEAR_S}; includeSubDomains",
    "Cross-Origin-Opener-Policy": "same-origin",
}

IMAGE_SIGNATURES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
}
WEBP_HEADER_LENGTH = 12


def new_token() -> str:
    """Return a random manage token (shown to the reporter once, stored only as a hash)."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def new_pickup_code(length: int = PICKUP_CODE_LENGTH) -> str:
    """Return a random pickup code that is easy to read aloud."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def hash_secret(value: str) -> str:
    """Return the SHA-256 hex digest of a secret, which is what gets stored."""
    return hashlib.sha256(value.encode()).hexdigest()


def secret_matches(value: str | None, expected_hash: str) -> bool:
    """Compare a secret with a stored hash in constant time."""
    if not value or not expected_hash:
        return False
    return hmac.compare_digest(hash_secret(value), expected_hash)


def sniff_image(data: bytes) -> str | None:
    """Return the real MIME type of a JPEG, PNG or WebP, judged by its bytes."""
    for signature, mime in IMAGE_SIGNATURES.items():
        if data.startswith(signature):
            return mime
    if len(data) >= WEBP_HEADER_LENGTH and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class SlidingWindowCounter:
    """Thread-safe count of recent events per key, forgetting events older than `window_s`."""

    def __init__(self, window_s: float) -> None:
        """Count events within the last `window_s` seconds."""
        self.window_s = window_s
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def count(self, key: str, now: float | None = None) -> int:
        """Number of events for `key` still inside the window."""
        with self._lock:
            return len(self._recent(key, self._now(now)))

    def add(self, key: str, now: float | None = None) -> int:
        """Record an event for `key` and return the new count."""
        when = self._now(now)
        with self._lock:
            window = self._recent(key, when)
            window.append(when)
            if len(self._events) > MAX_TRACKED_KEYS:
                self._events = {k: v for k, v in self._events.items() if v}
            return len(window)

    @staticmethod
    def _now(now: float | None) -> float:
        return time.monotonic() if now is None else now

    def _recent(self, key: str, now: float) -> deque[float]:
        window = self._events.setdefault(key, deque())
        while window and now - window[0] > self.window_s:
            window.popleft()
        return window


class RateLimiter:
    """Allow each client at most `per_minute` write requests per minute (per instance)."""

    def __init__(self, per_minute: int) -> None:
        """Create a limiter allowing `per_minute` requests per client."""
        self.per_minute = per_minute
        self._counter = SlidingWindowCounter(ONE_MINUTE_S)

    def allow(self, key: str, now: float | None = None) -> bool:
        """Record a request from `key` if it is within the limit; return whether it is allowed."""
        if self._counter.count(key, now) >= self.per_minute:
            return False
        self._counter.add(key, now)
        return True


class FailureTracker:
    """Temporary lockout after repeated wrong secrets for the same target.

    Keyed by the thing being guessed (a case or a match), not by IP address, so
    rotating IPs or spoofing proxy headers does not help an attacker. Lockouts
    expire after `window_s`, so a real user is never locked out for good.
    """

    def __init__(self, max_failures: int = MAX_WRONG_SECRETS, window_s: float = LOCKOUT_WINDOW_S) -> None:
        """Lock a target after `max_failures` wrong guesses within `window_s` seconds."""
        self.max_failures = max_failures
        self._counter = SlidingWindowCounter(window_s)

    def locked(self, key: str, now: float | None = None) -> bool:
        """Return True while `key` has too many recent failures."""
        return self._counter.count(key, now) >= self.max_failures

    def record(self, key: str, now: float | None = None) -> None:
        """Record one wrong guess against `key`."""
        self._counter.add(key, now)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to every response and set caching per path."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Add the headers. API responses are never cached; versioned assets are cached for a year."""
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        path = request.url.path
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif path.startswith("/static/") and request.query_params.get("v"):
            response.headers["Cache-Control"] = f"public, max-age={ONE_YEAR_S}, immutable"
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject oversized requests from their Content-Length before reading the body."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        """Refuse requests declaring more than `max_bytes`."""
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Return 413 for a declared size over the limit; otherwise continue."""
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > self.max_bytes:
            return JSONResponse({"detail": "Request is too large."}, status_code=413)
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Apply a `RateLimiter` to write requests, keyed by client address."""

    def __init__(self, app: ASGIApp, limiter: RateLimiter) -> None:
        """Wrap `app` with `limiter`."""
        super().__init__(app)
        self.limiter = limiter

    @staticmethod
    def client_key(request: Request) -> str:
        """The first X-Forwarded-For address (set by the hosting proxy), else the socket peer."""
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        return forwarded or (request.client.host if request.client else "unknown")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Return 429 when a client exceeds the write limit."""
        if request.method in WRITE_METHODS and not self.limiter.allow(self.client_key(request)):
            return JSONResponse(
                {"detail": "Too many requests. Please wait a minute."},
                status_code=429,
                headers={"Retry-After": str(int(ONE_MINUTE_S))},
            )
        return await call_next(request)
