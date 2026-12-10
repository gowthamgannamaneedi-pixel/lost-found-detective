"""Deterministic candidate scoring.

Cheap signals (category, time, place, words) rank every open item first, so the
language model only sees the few best candidates. That keeps matching fast and
cheap and still works with no API key.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import timedelta

from .models import Category, Item, ItemKind

WEIGHTS = {"category": 0.25, "text": 0.40, "time": 0.15, "location": 0.20}
MAX_DAYS = 30.0
MAX_KM = 15.0
CLOCK_SKEW = timedelta(hours=24)

STOPWORDS = frozenset(
    """a an and are as at be by for from has have i in is it its my near of on or
    our that the this to was were with lost found left dropped picked item"""
    .split()
)
_TOKEN = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text.lower()) if len(t) > 1 and t not in STOPWORDS}


def overlap(a: set[str], b: set[str]) -> float:
    """Overlap coefficient: forgiving when one description is much shorter."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def item_text(item: Item) -> set[str]:
    return tokens(" ".join([item.title, item.description, *item.attributes]))


@dataclass
class Score:
    total: float
    reasons: list[str] = field(default_factory=list)


def score_pair(lost: Item, found: Item) -> Score:
    """Score how likely `found` is the item described by `lost`, in [0, 1]."""
    if lost.kind is not ItemKind.LOST or found.kind is not ItemKind.FOUND:
        raise ValueError("score_pair expects (lost, found)")

    # An item cannot be found well before it was lost.
    if found.occurred_at < lost.occurred_at - CLOCK_SKEW:
        return Score(0.0, ["found before it was lost"])

    reasons: list[str] = []

    if lost.category == found.category:
        category = 1.0
        reasons.append(f"same category ({lost.category.value})")
    elif Category.OTHER in (lost.category, found.category):
        category = 0.4
    else:
        category = 0.0

    shared = item_text(lost) & item_text(found)
    text = overlap(item_text(lost), item_text(found))
    if shared:
        reasons.append("shared details: " + ", ".join(sorted(shared)[:6]))

    days = abs((found.occurred_at - lost.occurred_at).total_seconds()) / 86400
    time = max(0.0, 1 - days / MAX_DAYS)
    reasons.append(f"{days:.1f} days apart")

    if None not in (lost.latitude, lost.longitude, found.latitude, found.longitude):
        km = haversine_km(lost.latitude, lost.longitude, found.latitude, found.longitude)
        location = max(0.0, 1 - km / MAX_KM)
        reasons.append(f"{km:.1f} km apart")
    else:
        location = overlap(tokens(lost.location_name), tokens(found.location_name))
        if location > 0:
            reasons.append("similar location names")

    total = (
        WEIGHTS["category"] * category
        + WEIGHTS["text"] * text
        + WEIGHTS["time"] * time
        + WEIGHTS["location"] * location
    )
    return Score(round(min(1.0, total), 4), reasons)


def top_candidates(
    item: Item, pool: list[Item], limit: int = 5, floor: float = 0.25
) -> list[tuple[Item, Score]]:
    """Best `limit` items of the opposite kind whose score reaches `floor`."""
    scored: list[tuple[Item, Score]] = []
    for other in pool:
        if other.id == item.id or other.kind is item.kind:
            continue
        lost, found = (item, other) if item.kind is ItemKind.LOST else (other, item)
        score = score_pair(lost, found)
        if score.total >= floor:
            scored.append((other, score))
    scored.sort(key=lambda pair: pair[1].total, reverse=True)
    return scored[:limit]
