"""Health, configuration and live statistics."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import WorkflowDep
from ..models import CaseCounts, Category
from ..schemas import HealthOut, InfoOut

router = APIRouter()


@router.get("/healthz", include_in_schema=False)
def healthz() -> HealthOut:
    """Liveness probe for the hosting platform."""
    return HealthOut()


@router.get("/api/info")
def info(wf: WorkflowDep) -> InfoOut:
    """Report which AI engine and storage backend are active."""
    return InfoOut(ai=wf.ai.name, storage=wf.settings.storage_backend, categories=list(Category))


@router.get("/api/stats")
def stats(wf: WorkflowDep) -> CaseCounts:
    """Live totals for the case board."""
    return wf.counts.get()
