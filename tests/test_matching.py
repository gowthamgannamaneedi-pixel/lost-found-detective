from datetime import timedelta

import pytest

from app.matching import (
    OTHER_CATEGORY_CREDIT,
    category_signal,
    haversine_km,
    location_signal,
    overlap,
    score_pair,
    text_signal,
    time_signal,
    tokens,
    top_candidates,
)
from app.models import Category, Item, ItemKind

from .conftest import NOW


def make(kind: ItemKind, **kw) -> Item:
    base = dict(
        kind=kind,
        title="Blue backpack",
        description="Blue Wildcraft backpack with laptop sleeve",
        category=Category.BAG,
        location_name="Main gate",
        occurred_at=NOW - timedelta(days=1),
        contact_email="a@example.com",
        token_hash="x",
    )
    base.update(kw)
    return Item(**base)


def test_tokens_drop_stopwords_and_case():
    assert tokens("The BLUE bag was lost near the Gate") == {"blue", "bag", "gate"}


def test_overlap_handles_empty():
    assert overlap(set(), {"a"}) == 0.0
    assert overlap({"a", "b"}, {"a"}) == 1.0


def test_haversine_known_distance():
    # Hyderabad to Bengaluru is roughly 500 km.
    assert 480 < haversine_km(17.385, 78.4867, 12.9716, 77.5946) < 520


def test_identical_items_score_high():
    lost = make(ItemKind.LOST)
    found = make(ItemKind.FOUND, occurred_at=NOW)
    assert score_pair(lost, found).total > 0.8


def test_found_before_lost_is_impossible():
    lost = make(ItemKind.LOST, occurred_at=NOW)
    found = make(ItemKind.FOUND, occurred_at=NOW - timedelta(days=5))
    assert score_pair(lost, found).total == 0.0


def test_different_category_scores_lower():
    lost = make(ItemKind.LOST)
    same = make(ItemKind.FOUND)
    other = make(ItemKind.FOUND, category=Category.KEYS)
    assert score_pair(lost, other).total < score_pair(lost, same).total


def test_coordinates_beat_far_away():
    lost = make(ItemKind.LOST, latitude=17.44, longitude=78.34)
    near = make(ItemKind.FOUND, latitude=17.441, longitude=78.341)
    far = make(ItemKind.FOUND, latitude=12.97, longitude=77.59)
    assert score_pair(lost, near).total > score_pair(lost, far).total


def test_score_pair_rejects_wrong_order():
    with pytest.raises(ValueError):
        score_pair(make(ItemKind.FOUND), make(ItemKind.LOST))


def test_top_candidates_only_opposite_kind_and_sorted():
    lost = make(ItemKind.LOST)
    pool = [
        make(ItemKind.LOST),
        make(ItemKind.FOUND, title="Phone", description="Samsung phone black", category=Category.ELECTRONICS),
        make(ItemKind.FOUND),
    ]
    result = top_candidates(lost, pool)
    assert all(item.kind is ItemKind.FOUND for item, _ in result)
    scores = [s.total for _, s in result]
    assert scores == sorted(scores, reverse=True)
    assert result[0][0].title == "Blue backpack"


def test_each_signal_explains_itself():
    lost = make(ItemKind.LOST, title="Blue Nike backpack")
    found = make(ItemKind.FOUND, title="Nike backpack, blue", category=Category.OTHER)
    assert category_signal(lost, found).value == OTHER_CATEGORY_CREDIT
    assert "nike" in text_signal(lost, found).reason
    assert time_signal(lost, found).reason.endswith("days apart")
    assert location_signal(lost, found).reason == "similar location names"
