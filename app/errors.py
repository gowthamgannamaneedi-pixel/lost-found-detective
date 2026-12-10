"""Domain errors. Each class carries the HTTP status the API layer should return."""

from __future__ import annotations


class WorkflowError(Exception):
    """Base class for expected failures that are safe to show to the user."""

    status_code = 400

    def __init__(self, message: str) -> None:
        """Store a user-facing message."""
        super().__init__(message)
        self.message = message


class NotFoundError(WorkflowError):
    """The item or match does not exist, or the caller may not see it."""

    status_code = 404


class ConflictError(WorkflowError):
    """The request does not fit the current state of the case."""

    status_code = 409


class LockedError(WorkflowError):
    """Too many wrong secrets: the target is locked for a while."""

    status_code = 429


class InvalidCodeError(WorkflowError):
    """The pickup code given at handover is wrong."""

    status_code = 400
