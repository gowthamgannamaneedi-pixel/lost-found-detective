"""Application factory: middleware, routes and the static front end."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .ai import AIProvider, build_ai
from .config import Settings, get_settings
from .errors import WorkflowError
from .routes import cases, items, meta
from .security import BodySizeLimitMiddleware, RateLimiter, RateLimitMiddleware, SecurityHeadersMiddleware
from .storage import Repository, build_repository
from .workflow import Workflow

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
FORM_OVERHEAD_BYTES = 64 * 1024
GZIP_MIN_BYTES = 512


class JsonFormatter(logging.Formatter):
    """One JSON object per line, which Cloud Logging parses into structured entries."""

    def format(self, record: logging.LogRecord) -> str:
        """Render `record` as a single JSON line."""
        entry = {"severity": record.levelname, "message": record.getMessage(), "logger": record.name}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def configure_logging() -> None:
    """Send structured JSON logs to stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def workflow_error_handler(_: Request, exc: Exception) -> JSONResponse:
    """Turn an expected domain error into a JSON response with its status code."""
    if not isinstance(exc, WorkflowError):  # registered only for WorkflowError
        raise exc
    return JSONResponse({"detail": exc.message}, status_code=exc.status_code)


def index() -> FileResponse:
    """Serve the single-page front end."""
    return FileResponse(STATIC_DIR / "index.html")


def create_app(
    settings: Settings | None = None,
    repo: Repository | None = None,
    ai: AIProvider | None = None,
) -> FastAPI:
    """Build the application. Tests pass in their own settings, storage and AI."""
    settings = settings or get_settings()
    repo = repo or build_repository(settings.storage_backend, settings.gcp_project)
    ai = ai or build_ai(settings.gemini_api_key, settings.gemini_model)

    app = FastAPI(
        title="Lost & Found Detective",
        version="1.0.0",
        description="Agentic matching, ownership verification and recovery for lost items.",
    )
    app.state.workflow = Workflow(repo, ai, settings)

    app.add_middleware(RateLimitMiddleware, limiter=RateLimiter(settings.rate_limit_per_minute))
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(GZipMiddleware, minimum_size=GZIP_MIN_BYTES)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_upload_bytes + FORM_OVERHEAD_BYTES)
    app.add_exception_handler(WorkflowError, workflow_error_handler)

    for module in (meta, items, cases):
        app.include_router(module.router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.add_api_route("/", index, methods=["GET", "HEAD"], include_in_schema=False)
    return app


configure_logging()
app = create_app()
