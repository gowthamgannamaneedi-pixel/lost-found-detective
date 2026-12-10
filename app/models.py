"""Domain models. Private fields never leave the server through Public* views."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator

EMAIL_PATTERN = r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,24}$"


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex


class ItemKind(str, Enum):
    LOST = "lost"
    FOUND = "found"

    @property
    def opposite(self) -> ItemKind:
        return ItemKind.FOUND if self is ItemKind.LOST else ItemKind.LOST


class Category(str, Enum):
    ELECTRONICS = "electronics"
    WALLET = "wallet"
    KEYS = "keys"
    BAG = "bag"
    ID_CARD = "id_card"
    JEWELRY = "jewelry"
    CLOTHING = "clothing"
    DOCUMENTS = "documents"
    OTHER = "other"


class ItemStatus(str, Enum):
    OPEN = "open"
    RECOVERED = "recovered"


class MatchStatus(str, Enum):
    PROPOSED = "proposed"
    VERIFYING = "verifying"
    VERIFIED = "verified"
    REJECTED = "rejected"
    RECOVERED = "recovered"


class ReportIn(BaseModel):
    """Validated input for a new lost or found report."""

    kind: ItemKind
    title: str = Field(min_length=3, max_length=80)
    description: str = Field(min_length=10, max_length=1000)
    category: Category
    location_name: str = Field(min_length=2, max_length=120)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    occurred_at: datetime
    contact_email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    hidden_details: str = Field(default="", max_length=500)

    @field_validator("title", "description", "location_name", "hidden_details")
    @classmethod
    def _strip(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("occurred_at")
    @classmethod
    def _not_future(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        if value > utcnow() + timedelta(hours=1):
            raise ValueError("occurred_at cannot be in the future")
        return value

    @model_validator(mode="after")
    def _coords_together(self) -> ReportIn:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be given together")
        if self.kind is ItemKind.FOUND and len(self.hidden_details) < 5:
            raise ValueError("found reports need hidden_details: a detail only the real owner would know")
        return self


class Item(BaseModel):
    id: str = Field(default_factory=new_id)
    kind: ItemKind
    title: str
    description: str
    category: Category
    location_name: str
    latitude: float | None = None
    longitude: float | None = None
    occurred_at: datetime
    contact_email: str
    hidden_details: str = ""
    attributes: list[str] = Field(default_factory=list)
    ai_summary: str = ""
    status: ItemStatus = ItemStatus.OPEN
    token_hash: str
    created_at: datetime = Field(default_factory=utcnow)


class PublicItem(BaseModel):
    """What anyone may see. No contact details, no hidden details."""

    id: str
    kind: ItemKind
    title: str
    description: str
    category: Category
    location_name: str
    occurred_at: datetime
    attributes: list[str]
    ai_summary: str
    status: ItemStatus
    created_at: datetime

    @classmethod
    def of(cls, item: Item) -> PublicItem:
        return cls(**item.model_dump(include=set(cls.model_fields)))


class Match(BaseModel):
    id: str = Field(default_factory=new_id)
    lost_id: str
    found_id: str
    score: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)
    status: MatchStatus = MatchStatus.PROPOSED
    questions: list[str] = Field(default_factory=list)
    attempts: int = 0
    feedback: str = ""
    pickup_code_hash: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Notification(BaseModel):
    id: str = Field(default_factory=new_id)
    item_id: str
    message: str
    agent: str = "system"  # which agent acted: intake, matching, verification, recovery
    created_at: datetime = Field(default_factory=utcnow)


class AnswersIn(BaseModel):
    answers: list[str] = Field(min_length=1, max_length=5)

    @field_validator("answers")
    @classmethod
    def _limit(cls, values: list[str]) -> list[str]:
        cleaned = [" ".join(v.split())[:300] for v in values]
        if not any(cleaned):
            raise ValueError("at least one answer is required")
        return cleaned


class PickupIn(BaseModel):
    pickup_code: str = Field(min_length=6, max_length=12, pattern=r"^[A-Z0-9]+$")
