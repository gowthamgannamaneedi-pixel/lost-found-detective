"""Persistence: an in-memory repository for local use and tests, Firestore in production."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any, Protocol, override

from .models import CaseCounts, Category, Item, ItemKind, ItemStatus, Match, MatchStatus, Notification

if TYPE_CHECKING:
    from google.cloud.firestore import Query

FIRESTORE_SCAN_LIMIT = 500
"""Most documents read for one listing; keeps a single request cheap."""


def newest_first(notes: list[Notification]) -> list[Notification]:
    """Sort notifications newest first; ties (same clock tick) keep the later-written one first."""
    ordered = sorted(notes, key=lambda n: n.created_at)
    ordered.reverse()
    return ordered


class Repository(Protocol):
    """Storage operations the workflow needs. Implementations return copies, never live objects."""

    def add_item(self, item: Item) -> None:
        """Store a new item."""
        ...

    def get_item(self, item_id: str) -> Item | None:
        """Return the item, or None if it does not exist."""
        ...

    def update_item(self, item: Item) -> None:
        """Replace a stored item."""
        ...

    def list_items(
        self,
        kind: ItemKind | None = None,
        category: Category | None = None,
        status: ItemStatus | None = None,
        limit: int = 100,
    ) -> list[Item]:
        """Newest items first, filtered by any of kind, category and status."""
        ...

    def add_match(self, match: Match) -> None:
        """Store a new match."""
        ...

    def get_match(self, match_id: str) -> Match | None:
        """Return the match, or None if it does not exist."""
        ...

    def update_match(self, match: Match) -> None:
        """Replace a stored match."""
        ...

    def matches_for_item(self, item_id: str) -> list[Match]:
        """Every match involving the item, best score first."""
        ...

    def add_notification(self, note: Notification) -> None:
        """Store a notification."""
        ...

    def notifications_for_item(self, item_id: str) -> list[Notification]:
        """The item's notifications, newest first."""
        ...

    def counts(self) -> CaseCounts:
        """Totals for the live case board."""
        ...


class InMemoryRepository(Repository):
    """Thread-safe, dict-backed store. Data is lost on restart."""

    def __init__(self) -> None:
        """Create an empty store."""
        self._lock = threading.Lock()
        self._items: dict[str, Item] = {}
        self._matches: dict[str, Match] = {}
        self._notes: dict[str, list[Notification]] = {}

    @override
    def add_item(self, item: Item) -> None:
        with self._lock:
            self._items[item.id] = item.model_copy()

    @override
    def get_item(self, item_id: str) -> Item | None:
        with self._lock:
            item = self._items.get(item_id)
        return item.model_copy() if item else None

    @override
    def update_item(self, item: Item) -> None:
        self.add_item(item)

    @override
    def list_items(
        self,
        kind: ItemKind | None = None,
        category: Category | None = None,
        status: ItemStatus | None = None,
        limit: int = 100,
    ) -> list[Item]:
        with self._lock:
            items = [
                i.model_copy()
                for i in self._items.values()
                if (kind is None or i.kind == kind)
                and (category is None or i.category == category)
                and (status is None or i.status == status)
            ]
        items.sort(key=lambda i: i.created_at, reverse=True)
        return items[:limit]

    @override
    def add_match(self, match: Match) -> None:
        with self._lock:
            self._matches[match.id] = match.model_copy()

    @override
    def get_match(self, match_id: str) -> Match | None:
        with self._lock:
            match = self._matches.get(match_id)
        return match.model_copy() if match else None

    @override
    def update_match(self, match: Match) -> None:
        self.add_match(match)

    @override
    def matches_for_item(self, item_id: str) -> list[Match]:
        with self._lock:
            found = [m.model_copy() for m in self._matches.values() if item_id in (m.lost_id, m.found_id)]
        found.sort(key=lambda m: m.score, reverse=True)
        return found

    @override
    def add_notification(self, note: Notification) -> None:
        with self._lock:
            self._notes.setdefault(note.item_id, []).append(note.model_copy())

    @override
    def notifications_for_item(self, item_id: str) -> list[Notification]:
        with self._lock:
            notes = [n.model_copy() for n in self._notes.get(item_id, [])]
        return newest_first(notes)

    @override
    def counts(self) -> CaseCounts:
        with self._lock:
            open_items = [i for i in self._items.values() if i.status is ItemStatus.OPEN]
            return CaseCounts(
                open_lost=sum(i.kind is ItemKind.LOST for i in open_items),
                open_found=sum(i.kind is ItemKind.FOUND for i in open_items),
                matches=len(self._matches),
                reunited=sum(m.status is MatchStatus.RECOVERED for m in self._matches.values()),
            )


class FirestoreRepository(Repository):
    """Google Cloud Firestore store. Uses only equality filters, so no composite indexes are needed."""

    def __init__(self, project: str | None = None) -> None:
        """Connect to Firestore in `project` (or the default project)."""
        from google.cloud import firestore  # imported lazily: optional in tests

        self._db = firestore.Client(project=project)
        self._items = self._db.collection("items")
        self._matches = self._db.collection("matches")
        self._notes = self._db.collection("notifications")

    @staticmethod
    def _dump(model: Item | Match | Notification) -> dict[str, Any]:
        return model.model_dump(mode="json")

    @staticmethod
    def _count(query: Query) -> int:
        """Server-side COUNT aggregation: no documents are downloaded."""
        return int(query.count().get()[0][0].value)

    @override
    def add_item(self, item: Item) -> None:
        self._items.document(item.id).set(self._dump(item))

    @override
    def get_item(self, item_id: str) -> Item | None:
        snap = self._items.document(item_id).get()
        return Item.model_validate(snap.to_dict()) if snap.exists else None

    @override
    def update_item(self, item: Item) -> None:
        self.add_item(item)

    @override
    def list_items(
        self,
        kind: ItemKind | None = None,
        category: Category | None = None,
        status: ItemStatus | None = None,
        limit: int = 100,
    ) -> list[Item]:
        query = self._items
        for field, value in (("kind", kind), ("category", category), ("status", status)):
            if value is not None:
                query = query.where(field, "==", value.value)
        items = [Item.model_validate(s.to_dict()) for s in query.limit(FIRESTORE_SCAN_LIMIT).stream()]
        items.sort(key=lambda i: i.created_at, reverse=True)
        return items[:limit]

    @override
    def add_match(self, match: Match) -> None:
        self._matches.document(match.id).set(self._dump(match))

    @override
    def get_match(self, match_id: str) -> Match | None:
        snap = self._matches.document(match_id).get()
        return Match.model_validate(snap.to_dict()) if snap.exists else None

    @override
    def update_match(self, match: Match) -> None:
        self.add_match(match)

    @override
    def matches_for_item(self, item_id: str) -> list[Match]:
        results: dict[str, Match] = {}
        for field in ("lost_id", "found_id"):
            for snap in self._matches.where(field, "==", item_id).stream():
                match = Match.model_validate(snap.to_dict())
                results[match.id] = match
        return sorted(results.values(), key=lambda m: m.score, reverse=True)

    @override
    def add_notification(self, note: Notification) -> None:
        self._notes.document(note.id).set(self._dump(note))

    @override
    def notifications_for_item(self, item_id: str) -> list[Notification]:
        snaps = self._notes.where("item_id", "==", item_id).stream()
        return newest_first([Notification.model_validate(s.to_dict()) for s in snaps])

    @override
    def counts(self) -> CaseCounts:
        open_items = self._items.where("status", "==", ItemStatus.OPEN.value)
        return CaseCounts(
            open_lost=self._count(open_items.where("kind", "==", ItemKind.LOST.value)),
            open_found=self._count(open_items.where("kind", "==", ItemKind.FOUND.value)),
            matches=self._count(self._matches),
            reunited=self._count(self._matches.where("status", "==", MatchStatus.RECOVERED.value)),
        )


def build_repository(backend: str, project: str | None) -> Repository:
    """Firestore when `backend` is "firestore", otherwise an in-memory store."""
    if backend == "firestore":
        return FirestoreRepository(project)
    return InMemoryRepository()
