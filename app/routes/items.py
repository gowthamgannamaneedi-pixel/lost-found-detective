"""Filing, searching and reading public reports."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError

from ..dependencies import WorkflowDep
from ..matching import item_text, tokens
from ..models import Category, ItemKind, ItemStatus, PublicItem, ReportIn
from ..schemas import AutofillOut, ReportOut
from ..security import sniff_image

router = APIRouter(prefix="/api")

SEARCH_POOL_SIZE = 300
BYTES_PER_MB = 1024 * 1024


def validation_errors(exc: ValidationError) -> list[dict[str, str]]:
    """Flatten Pydantic errors into `{field, message}` pairs the form can show."""
    return [
        {"field": ".".join(str(p) for p in e["loc"]) or "form", "message": e["msg"].removeprefix("Value error, ")}
        for e in exc.errors()
    ]


def read_image(upload: UploadFile, max_bytes: int) -> tuple[bytes, str]:
    """Read an upload within the size limit and confirm, from its bytes, that it is an image.

    Raises:
        HTTPException: 413 if the file is too large, 415 if it is not a JPEG, PNG or WebP.
    """
    data = upload.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(413, detail=f"Image is too large (max {max_bytes // BYTES_PER_MB} MB).")
    mime = sniff_image(data)
    if mime is None:
        raise HTTPException(415, detail="Image must be a JPEG, PNG or WebP file.")
    return data, mime


@router.post("/autofill")
def autofill(wf: WorkflowDep, image: Annotated[UploadFile, File()]) -> AutofillOut:
    """Suggest title, category and description from a photo. Nothing is stored."""
    suggestion = wf.ai.describe(*read_image(image, wf.settings.max_upload_bytes))
    if suggestion is None:
        raise HTTPException(503, detail="Photo autofill isn't available right now. Please fill in the form.")
    return AutofillOut(title=suggestion.title, category=suggestion.category, description=suggestion.description)


@router.post("/items", status_code=201)
def create_item(
    wf: WorkflowDep,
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
) -> ReportOut:
    """File a lost or found report. The manage token in the response is shown only once."""
    fields = {
        "kind": kind,
        "title": title,
        "description": description,
        "category": category,
        "location_name": location_name,
        "occurred_at": occurred_at,
        "contact_email": contact_email,
        "hidden_details": hidden_details,
        "latitude": latitude or None,
        "longitude": longitude or None,
    }
    try:
        report = ReportIn.model_validate(fields)
    except ValidationError as exc:
        raise HTTPException(422, detail=validation_errors(exc)) from None

    data, mime = (None, None)
    if image is not None and image.filename:
        data, mime = read_image(image, wf.settings.max_upload_bytes)
    result = wf.report(report, data, mime)
    return ReportOut(item=PublicItem.of(result.item), manage_token=result.token, matches=len(result.matches))


@router.get("/items")
def list_items(
    wf: WorkflowDep,
    kind: ItemKind | None = None,
    category: Category | None = None,
    q: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[PublicItem]:
    """Search open reports by kind, category and keywords (all keywords must appear)."""
    items = wf.repo.list_items(kind=kind, category=category, status=ItemStatus.OPEN, limit=SEARCH_POOL_SIZE)
    wanted = tokens(q)
    if wanted:
        items = [i for i in items if wanted <= (item_text(i) | tokens(i.location_name))]
    return [PublicItem.of(i) for i in items[:limit]]


@router.get("/items/{item_id}")
def get_item(wf: WorkflowDep, item_id: str) -> PublicItem:
    """Public details of one report."""
    item = wf.repo.get_item(item_id)
    if item is None:
        raise HTTPException(404, detail="Item not found.")
    return PublicItem.of(item)
