"""Shared FastAPI dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from .workflow import Workflow


def get_workflow(request: Request) -> Workflow:
    """Return the workflow created for this application instance."""
    workflow: Workflow = request.app.state.workflow
    return workflow


WorkflowDep = Annotated[Workflow, Depends(get_workflow)]
"""The application's workflow, injected into route handlers."""

TokenHeader = Annotated[str | None, Header(alias="X-Manage-Token")]
"""A reporter's manage token, sent in a header so it never appears in URLs or logs."""
