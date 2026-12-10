"""HTTP API and static frontend."""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .agents import Workflow, WorkflowError
from .ai import AIProvider, build_ai
from .config import Settings, get_settings
from .matching import item_text, tokens
from .models import (
    AnswersIn,
    Category,
    Item,
    ItemKind,
    ItemStatus,
    Match,
    PickupIn,
    PublicItem,
    ReportIn,
)
from .security import (
    BodySizeLimitMiddleware,
    RateLimiter,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    sniff_image,
)
from .storage import Repository, build_repository

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
STATS_TTL_S = 5.0
TokenHeader = Annotated[str | None, Header(alias="X-Manage-Token")]


class JsonFormatter(logging.Formatter):
    """One JSON object per line, which Cloud Logging parses into structured entries."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {"severity": record.levelname, "message": record.getMessage(), "logger": record.name}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def _errors(exc: ValidationError) -> list[dict[str, str]]:
    return [
        {"field": ".".join(str(p) for p in e["loc"]) or "form", "message": e["msg"].removeprefix("Value error, ")}
        for e in exc.errors()
    ]


def _case_match(match: Match, me: Item, wf: Workflow) -> dict:
    other_id = match.found_id if me.kind is ItemKind.LOST else match.lost_id
    other = wf.repo.get_item(other_id)
    return {
        "id": match.id,
        "score": match.score,
        "reasons": match.reasons,
        "status": match.status.value,
        "questions": match.questions if me.kind is ItemKind.LOST else [],
        "attempts": match.attempts,
        "feedback": match.feedback,
        "counterpart": PublicItem.of(other).model_dump(mode="json") if other else None,
    }


def create_app(
    settings: Settings | None = None,
    repo: Repository | None = None,
    ai: AIProvider | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    repo = repo or build_repository(settings.storage_backend, settings.gcp_project)
    ai = ai or build_ai(settings.gemini_api_key, settings.gemini_model)
    wf = Workflow(repo, ai, settings)

    app = FastAPI(
        title="Lost & Found Detective",
        version="1.0.0",
        description="Agentic matching, ownership verification and recovery for lost items.",
    )
    app.add_middleware(RateLimitMiddleware, limiter=RateLimiter(settings.rate_limit_per_minute))
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(GZipMiddleware, minimum_size=512)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_upload_bytes + 64 * 1024)
    app.state.workflow = wf

    @app.exception_handler(WorkflowError)
    def _workflow_error(_: Request, exc: WorkflowError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status_code)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/api/info")
    def info() -> dict:
        return {"ai": ai.name, "storage": settings.storage_backend, "categories": [c.value for c in Category]}

    def read_image(upload: UploadFile) -> tuple[bytes, str]:
        """Read an upload within the size limit and confirm it is really an image."""
        data = upload.file.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes:
            raise HTTPException(413, detail="Image is too large (max 5 MB).")
        mime = sniff_image(data)
        if mime is None:
            raise HTTPException(415, detail="Image must be a JPEG, PNG or WebP file.")
        return data, mime

    stats_cache: dict = {"at": 0.0, "data": None}

    @app.get("/api/stats")
    def stats() -> dict:
        """Live counts for the case board, cached briefly so polling stays cheap."""
        now = time.monotonic()
        if stats_cache["data"] is None or now - stats_cache["at"] > STATS_TTL_S:
            stats_cache["data"] = repo.counts()
            stats_cache["at"] = now
        return stats_cache["data"]

    @app.post("/api/autofill")
    def autofill(image: Annotated[UploadFile, File()]) -> dict:
        """Suggest title, category and description from a photo. Nothing is stored."""
        data, mime = read_image(image)
        suggestion = ai.describe(data, mime)
        if suggestion is None:
            raise HTTPException(503, detail="Photo autofill isn't available right now. Please fill in the form.")
        return {
            "title": suggestion.title,
            "category": suggestion.category.value,
            "description": suggestion.description,
        }

    @app.post("/api/items", status_code=201)
    def create_item(
        kind: Annotated[str, Form()],
        title: Annotated[str, Form()],
        description: Annotated[str, Form()],
        category: Annotated[str, Form()],
        location_name: Annotated[str, Form()],
        occurred_at: Annotated[str, Form()],
        contact_email: Annotated[str, Form()],
        hidden_details: Annotated[str, Form()] = "",
        latitude: Annotated[str, Form()] = "",
        longitude: Annotated[str, Form()] = "",
        image: Annotated[UploadFile | None, File()] = None,
    ) -> dict:
        try:
            report = ReportIn(
                kind=kind,
                title=title,
                description=description,
                category=category,
                location_name=location_name,
                occurred_at=occurred_at,
                contact_email=contact_email.strip(),
                hidden_details=hidden_details,
                latitude=latitude or None,
                longitude=longitude or None,
            )
        except ValidationError as exc:
            raise HTTPException(422, detail=_errors(exc)) from None

        data, mime = read_image(image) if image is not None and image.filename else (None, None)
        result = wf.report(report, data, mime)
        stats_cache["data"] = None
        return {
            "item": PublicItem.of(result.item).model_dump(mode="json"),
            "manage_token": result.token,
            "matches": len(result.matches),
        }

    @app.get("/api/items")
    def list_items(
        kind: ItemKind | None = None,
        category: Category | None = None,
        q: Annotated[str, Query(max_length=100)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> list[dict]:
        items = repo.list_items(kind=kind, category=category, status=ItemStatus.OPEN, limit=300)
        wanted = tokens(q)
        if wanted:
            items = [i for i in items if wanted <= (item_text(i) | tokens(i.location_name))]
        return [PublicItem.of(i).model_dump(mode="json") for i in items[:limit]]

    @app.get("/api/items/{item_id}")
    def get_item(item_id: str) -> dict:
        item = repo.get_item(item_id)
        if item is None:
            raise HTTPException(404, detail="Item not found.")
        return PublicItem.of(item).model_dump(mode="json")

    @app.get("/api/cases/{item_id}")
    def get_case(item_id: str, token: TokenHeader = None) -> dict:
        me = wf.authorize(item_id, token)
        return {
            "item": PublicItem.of(me).model_dump(mode="json"),
            "matches": [_case_match(m, me, wf) for m in repo.matches_for_item(me.id)],
            "notifications": [
                {"message": n.message, "agent": n.agent, "created_at": n.created_at.isoformat()}
                for n in repo.notifications_for_item(me.id)
            ],
        }

    @app.post("/api/cases/{item_id}/matches/{match_id}/verify")
    def start_verification(item_id: str, match_id: str, token: TokenHeader = None) -> dict:
        me = wf.authorize(item_id, token)
        match = wf.start_verification(match_id, me)
        return {"status": match.status.value, "questions": match.questions}

    @app.post("/api/cases/{item_id}/matches/{match_id}/answers")
    def submit_answers(item_id: str, match_id: str, body: AnswersIn, token: TokenHeader = None) -> dict:
        me = wf.authorize(item_id, token)
        match, code = wf.submit_answers(match_id, me, body.answers)
        stats_cache["data"] = None
        return {"status": match.status.value, "feedback": match.feedback, "pickup_code": code}

    @app.post("/api/cases/{item_id}/matches/{match_id}/pickup")
    def confirm_pickup(item_id: str, match_id: str, body: PickupIn, token: TokenHeader = None) -> dict:
        me = wf.authorize(item_id, token)
        match = wf.confirm_pickup(match_id, me, body.pickup_code)
        stats_cache["data"] = None
        return {"status": match.status.value}

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


configure_logging()
app = create_app()
