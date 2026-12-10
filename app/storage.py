"""Persistence: an in-memory repository for local use and tests, Firestore in production."""

from __future__ import annotations

import threading
from typing import Protocol

from .models import Category, Item, ItemKind, ItemStatus, Match, MatchStatus, Notification


class Repository(Protocol):
    def add_item(self, item: Item) -> None: ...
    def get_item(self, item_id: str) -> Item | None: ...
    def update_item(self, item: Item) -> None: ...
    def list_items(
        self,
        kind: ItemKind | None = None,
        category: Category | None = None,
        status: ItemStatus | None = None,
        limit: int = 100,
    ) -> list[Item]: ...
    def add_match(self, match: Match) -> None: ...
    def get_match(self, match_id: str) -> Match | None: ...
    def update_match(self, match: Match) -> None: ...
    def matches_for_item(self, item_id: str) -> list[Match]: ...
    def add_notification(self, note: Notification) -> None: ...
    def notifications_for_item(self, item_id: str) -> list[Notification]: ...
    def counts(self) -> dict[str, int]: ...


def _empty_counts() -> dict[str, int]:
    return {"open_lost": 0, "open_found": 0, "matches": 0, "reunited": 0}


class InMemoryRepository:
    """Thread-safe dict-backed store. Data is lost on restart."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, Item] = {}
        self._matches: dict[str, Match] = {}
        self._notes: dict[str, list[Notification]] = {}

    def add_item(self, item: Item) -> None:
        with self._lock:
            self._items[item.id] = item.model_copy()

    def get_item(self, item_id: str) -> Item | None:
        item = self._items.get(item_id)
        return item.model_copy() if item else None

    def update_item(self, item: Item) -> None:
        self.add_item(item)

    def list_items(self, kind=None, category=None, status=None, limit=100) -> list[Item]:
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

    def add_match(self, match: Match) -> None:
        with self._lock:
            self._matches[match.id] = match.model_copy()

    def get_match(self, match_id: str) -> Match | None:
        match = self._matches.get(match_id)
        return match.model_copy() if match else None

    def update_match(self, match: Match) -> None:
        self.add_match(match)

    def matches_for_item(self, item_id: str) -> list[Match]:
        with self._lock:
            found = [
                m.model_copy()
                for m in self._matches.values()
                if item_id in (m.lost_id, m.found_id)
            ]
        found.sort(key=lambda m: m.score, reverse=True)
        return found

    def add_notification(self, note: Notification) -> None:
        with self._lock:
            self._notes.setdefault(note.item_id, []).append(note)

    def notifications_for_item(self, item_id: str) -> list[Notification]:
        with self._lock:
            notes = list(self._notes.get(item_id, []))
        notes.sort(key=lambda n: n.created_at, reverse=True)
        return notes

    def counts(self) -> dict[str, int]:
        result = _empty_counts()
        with self._lock:
            for item in self._items.values():
                if item.status is ItemStatus.OPEN:
                    result[f"open_{item.kind.value}"] += 1
            result["matches"] = len(self._matches)
            result["reunited"] = sum(m.status is MatchStatus.RECOVERED for m in self._matches.values())
        return result


class FirestoreRepository:
    """Google Cloud Firestore store. Uses only equality filters, so no composite indexes."""

    def __init__(self, project: str | None = None) -> None:
        from google.cloud import firestore  # imported lazily: optional in tests

        self._db = firestore.Client(project=project)
        self._items = self._db.collection("items")
        self._matches = self._db.collection("matches")
        self._notes = self._db.collection("notifications")

    @staticmethod
    def _dump(model) -> dict:
        return model.model_dump(mode="json")

    def add_item(self, item: Item) -> None:
        self._items.document(item.id).set(self._dump(item))

    def get_item(self, item_id: str) -> Item | None:
        snap = self._items.document(item_id).get()
        return Item.model_validate(snap.to_dict()) if snap.exists else None

    def update_item(self, item: Item) -> None:
        self.add_item(item)

    def list_items(self, kind=None, category=None, status=None, limit=100) -> list[Item]:
        query = self._items
        if kind is not None:
            query = query.where("kind", "==", kind.value)
        if category is not None:
            query = query.where("category", "==", category.value)
        if status is not None:
            query = query.where("status", "==", status.value)
        items = [Item.model_validate(s.to_dict()) for s in query.limit(500).stream()]
        items.sort(key=lambda i: i.created_at, reverse=True)
        return items[:limit]

    def add_match(self, match: Match) -> None:
        self._matches.document(match.id).set(self._dump(match))

    def get_match(self, match_id: str) -> Match | None:
        snap = self._matches.document(match_id).get()
        return Match.model_validate(snap.to_dict()) if snap.exists else None

    def update_match(self, match: Match) -> None:
        self.add_match(match)

    def matches_for_item(self, item_id: str) -> list[Match]:
        results: dict[str, Match] = {}
        for field in ("lost_id", "found_id"):
            for snap in self._matches.where(field, "==", item_id).stream():
                match = Match.model_validate(snap.to_dict())
                results[match.id] = match
        return sorted(results.values(), key=lambda m: m.score, reverse=True)

    def add_notification(self, note: Notification) -> None:
        self._notes.document(note.id).set(self._dump(note))

    def notifications_for_item(self, item_id: str) -> list[Notification]:
        notes = [
            Notification.model_validate(s.to_dict())
            for s in self._notes.where("item_id", "==", item_id).stream()
        ]
        notes.sort(key=lambda n: n.created_at, reverse=True)
        return notes

    @staticmethod
    def _count(query) -> int:
        """Server-side COUNT aggregation: no documents are downloaded."""
        return int(query.count().get()[0][0].value)

    def counts(self) -> dict[str, int]:
        open_items = self._items.where("status", "==", ItemStatus.OPEN.value)
        return {
            "open_lost": self._count(open_items.where("kind", "==", ItemKind.LOST.value)),
            "open_found": self._count(open_items.where("kind", "==", ItemKind.FOUND.value)),
            "matches": self._count(self._matches),
            "reunited": self._count(self._matches.where("status", "==", MatchStatus.RECOVERED.value)),
        }


def build_repository(backend: str, project: str | None) -> Repository:
    if backend == "firestore":
        return FirestoreRepository(project)
    return InMemoryRepository()
