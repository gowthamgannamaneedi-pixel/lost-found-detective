"""Deterministic candidate scoring.

Cheap signals (category, words, time, place) rank every open item first, so the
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
"""How much each signal contributes to the total score (sums to 1)."""

MAX_DAYS = 30.0
"""Reports this many days apart get no time credit."""
MAX_KM = 15.0
"""Reports this far apart get no location credit."""
CLOCK_SKEW = timedelta(hours=24)
"""Tolerance for a found report dated slightly before the loss."""
OTHER_CATEGORY_CREDIT = 0.4
"""Partial credit when either side chose "other" as the category."""
MAX_LISTED_WORDS = 6
EARTH_RADIUS_KM = 6371.0
SECONDS_PER_DAY = 86_400

DEFAULT_CANDIDATES = 5
DEFAULT_FLOOR = 0.25

STOPWORDS = frozenset(
    """a an and are as at be by for from has have i in is it its my near of on or
    our that the this to was were with lost found left dropped picked item""".split()
)
_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass
class Score:
    """A match score in [0, 1] with human-readable reasons."""

    total: float
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Signal:
    """One scoring signal: a value in [0, 1] and, if worth showing, a reason."""

    value: float
    reason: str | None = None


def tokens(text: str) -> set[str]:
    """Lowercase words of two or more characters, without common stopwords."""
    return {t for t in _TOKEN.findall(text.lower()) if len(t) > 1 and t not in STOPWORDS}


def overlap(a: set[str], b: set[str]) -> float:
    """Overlap coefficient: forgiving when one description is much shorter."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points, in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def item_text(item: Item) -> set[str]:
    """Words describing an item: title, description and extracted attributes."""
    return tokens(" ".join([item.title, item.description, *item.attributes]))


def category_signal(lost: Item, found: Item) -> Signal:
    """Full credit for the same category, partial if either side is "other"."""
    if lost.category == found.category:
        return Signal(1.0, f"same category ({lost.category.value})")
    if Category.OTHER in (lost.category, found.category):
        return Signal(OTHER_CATEGORY_CREDIT)
    return Signal(0.0)


def text_signal(lost: Item, found: Item) -> Signal:
    """Share of descriptive words in common."""
    lost_words, found_words = item_text(lost), item_text(found)
    shared = lost_words & found_words
    reason = "shared details: " + ", ".join(sorted(shared)[:MAX_LISTED_WORDS]) if shared else None
    return Signal(overlap(lost_words, found_words), reason)


def time_signal(lost: Item, found: Item) -> Signal:
    """Closer in time scores higher, falling to zero at `MAX_DAYS`."""
    days = abs((found.occurred_at - lost.occurred_at).total_seconds()) / SECONDS_PER_DAY
    return Signal(max(0.0, 1 - days / MAX_DAYS), f"{days:.1f} days apart")


def location_signal(lost: Item, found: Item) -> Signal:
    """Distance when both shared coordinates, otherwise similarity of the place names."""
    if lost.coordinates and found.coordinates:
        km = haversine_km(*lost.coordinates, *found.coordinates)
        return Signal(max(0.0, 1 - km / MAX_KM), f"{km:.1f} km apart")
    similarity = overlap(tokens(lost.location_name), tokens(found.location_name))
    return Signal(similarity, "similar location names" if similarity > 0 else None)


SIGNALS = {
    "category": category_signal,
    "text": text_signal,
    "time": time_signal,
    "location": location_signal,
}


def score_pair(lost: Item, found: Item) -> Score:
    """Score how likely `found` is the item described by `lost`, in [0, 1].

    Raises:
        ValueError: if the arguments are not a (lost, found) pair.
    """
    if lost.kind is not ItemKind.LOST or found.kind is not ItemKind.FOUND:
        raise ValueError("score_pair expects (lost, found)")
    if found.occurred_at < lost.occurred_at - CLOCK_SKEW:
        return Score(0.0, ["found before it was lost"])

    total, reasons = 0.0, []
    for name, signal_of in SIGNALS.items():
        signal = signal_of(lost, found)
        total += WEIGHTS[name] * signal.value
        if signal.reason:
            reasons.append(signal.reason)
    return Score(round(min(1.0, total), 4), reasons)


def top_candidates(
    item: Item, pool: list[Item], limit: int = DEFAULT_CANDIDATES, floor: float = DEFAULT_FLOOR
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
