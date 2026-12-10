"""Typed API responses. These also document the API in the OpenAPI schema at /docs."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from .models import AgentName, Category, Item, ItemKind, Match, MatchStatus, Notification, PublicItem


class HealthOut(BaseModel):
    """Liveness probe response."""

    status: str = "ok"


class InfoOut(BaseModel):
    """Which AI engine and storage are active, and the allowed categories."""

    ai: str
    storage: str
    categories: list[Category]


class AutofillOut(BaseModel):
    """Form suggestions read from a photo."""

    title: str
    category: Category
    description: str


class ReportOut(BaseModel):
    """A newly filed report. `manage_token` is shown only this once."""

    item: PublicItem
    manage_token: str
    matches: int


class CaseMatchOut(BaseModel):
    """A match as seen by one side of it. Questions are shown only to the owner."""

    id: str
    score: float
    reasons: list[str]
    status: MatchStatus
    questions: list[str]
    attempts: int
    feedback: str
    counterpart: PublicItem | None

    @classmethod
    def build(cls, match: Match, me: Item, counterpart: Item | None) -> CaseMatchOut:
        """View `match` from the side of `me`, with the other report's public details."""
        return cls(
            id=match.id,
            score=match.score,
            reasons=match.reasons,
            status=match.status,
            questions=match.questions if me.kind is ItemKind.LOST else [],
            attempts=match.attempts,
            feedback=match.feedback,
            counterpart=PublicItem.of(counterpart) if counterpart else None,
        )


class NotificationOut(BaseModel):
    """One entry on the case's agent-activity timeline."""

    message: str
    agent: AgentName
    created_at: datetime

    @classmethod
    def of(cls, note: Notification) -> NotificationOut:
        """Public view of a stored notification."""
        return cls(message=note.message, agent=note.agent, created_at=note.created_at)


class CaseOut(BaseModel):
    """Everything the holder of a manage token may see about their report."""

    item: PublicItem
    matches: list[CaseMatchOut]
    notifications: list[NotificationOut]


class VerificationOut(BaseModel):
    """Ownership questions for the claimant."""

    status: MatchStatus
    questions: list[str]


class AnswersOut(BaseModel):
    """Result of a set of answers; `pickup_code` is set only when verified."""

    status: MatchStatus
    feedback: str
    pickup_code: str | None


class PickupOut(BaseModel):
    """Result of a handover."""

    status: MatchStatus
