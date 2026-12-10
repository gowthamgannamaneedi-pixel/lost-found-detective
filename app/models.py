"""Domain models. Private fields never leave the server through Public* views."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator

EMAIL_PATTERN = r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,24}$"
PICKUP_CODE_PATTERN = r"^[A-Z0-9]+$"
FUTURE_TOLERANCE = timedelta(hours=1)
MIN_SECRET_LENGTH = 5


def utcnow() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def new_id() -> str:
    """Return a random, URL-safe identifier."""
    return uuid.uuid4().hex


def clean_text(value: str) -> str:
    """Collapse runs of whitespace into single spaces and trim the ends."""
    return " ".join(value.split())


class ItemKind(str, Enum):
    """Whether a report describes something lost or something found."""

    LOST = "lost"
    FOUND = "found"

    @property
    def opposite(self) -> ItemKind:
        """The kind of report this one should be matched against."""
        return ItemKind.FOUND if self is ItemKind.LOST else ItemKind.LOST


class Category(str, Enum):
    """Broad item categories used for filtering and matching."""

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
    """Lifecycle of a report."""

    OPEN = "open"
    RECOVERED = "recovered"


class MatchStatus(str, Enum):
    """Lifecycle of a proposed lost/found pairing."""

    PROPOSED = "proposed"
    VERIFYING = "verifying"
    VERIFIED = "verified"
    REJECTED = "rejected"
    RECOVERED = "recovered"

    @property
    def is_open(self) -> bool:
        """True while the match can still lead to a handover."""
        return self in {MatchStatus.PROPOSED, MatchStatus.VERIFYING}


class AgentName(str, Enum):
    """The agent responsible for a notification, shown on the case timeline."""

    INTAKE = "intake"
    MATCHING = "matching"
    VERIFICATION = "verification"
    RECOVERY = "recovery"
    SYSTEM = "system"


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
    def _clean(cls, value: str) -> str:
        return clean_text(value)

    @field_validator("contact_email", mode="before")
    @classmethod
    def _trim_email(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("occurred_at")
    @classmethod
    def _not_future(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        if value > utcnow() + FUTURE_TOLERANCE:
            raise ValueError("occurred_at cannot be in the future")
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> ReportIn:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be given together")
        if self.kind is ItemKind.FOUND and len(self.hidden_details) < MIN_SECRET_LENGTH:
            raise ValueError("found reports need hidden_details: a detail only the real owner would know")
        return self


class Item(BaseModel):
    """A stored report, including private fields that are never shown publicly."""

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

    @property
    def coordinates(self) -> tuple[float, float] | None:
        """Latitude and longitude, if the reporter shared their location."""
        if self.latitude is None or self.longitude is None:
            return None
        return self.latitude, self.longitude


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
        """Build the public view of an item, dropping every private field."""
        return cls(**item.model_dump(include=set(cls.model_fields)))


class Match(BaseModel):
    """A proposed pairing of a lost report with a found report."""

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

    def touch(self) -> None:
        """Record that the match changed just now."""
        self.updated_at = utcnow()


class Notification(BaseModel):
    """A private message in one item's case inbox."""

    id: str = Field(default_factory=new_id)
    item_id: str
    message: str
    agent: AgentName = AgentName.SYSTEM
    created_at: datetime = Field(default_factory=utcnow)


class CaseCounts(BaseModel):
    """Totals shown on the live case board."""

    open_lost: int = 0
    open_found: int = 0
    matches: int = 0
    reunited: int = 0


class AnswersIn(BaseModel):
    """A claimant's answers to the ownership questions."""

    answers: list[str] = Field(min_length=1, max_length=5)

    @field_validator("answers")
    @classmethod
    def _limit(cls, values: list[str]) -> list[str]:
        cleaned = [clean_text(v)[:300] for v in values]
        if not any(cleaned):
            raise ValueError("at least one answer is required")
        return cleaned


class PickupIn(BaseModel):
    """The one-time code the owner shows the finder at handover."""

    pickup_code: str = Field(min_length=6, max_length=12, pattern=PICKUP_CODE_PATTERN)
