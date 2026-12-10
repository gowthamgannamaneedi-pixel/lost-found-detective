from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai import HeuristicAI
from app.config import get_settings
from app.main import create_app
from app.storage import InMemoryRepository

NOW = datetime.now(timezone.utc)


def lost_form(**overrides) -> dict:
    data = {
        "kind": "lost",
        "title": "Black leather wallet",
        "description": "Black leather wallet with a red stitched border, Fossil brand",
        "category": "wallet",
        "location_name": "Central library second floor",
        "latitude": "17.4400",
        "longitude": "78.3480",
        "occurred_at": (NOW - timedelta(days=1)).isoformat(),
        "contact_email": "owner@example.com",
    }
    data.update(overrides)
    return data


def found_form(**overrides) -> dict:
    data = {
        "kind": "found",
        "title": "Leather wallet found",
        "description": "Black Fossil wallet, red stitched border, found under a desk",
        "category": "wallet",
        "location_name": "Library reading room",
        "latitude": "17.4405",
        "longitude": "78.3482",
        "occurred_at": (NOW - timedelta(hours=20)).isoformat(),
        "contact_email": "finder@example.com",
        "hidden_details": "metro card inside and a photo of a golden retriever dog",
    }
    data.update(overrides)
    return data


@pytest.fixture
def settings():
    return replace(get_settings(), storage_backend="memory", gemini_api_key=None, rate_limit_per_minute=1000)


@pytest.fixture
def repo():
    return InMemoryRepository()


@pytest.fixture
def client(settings, repo):
    return TestClient(create_app(settings=settings, repo=repo, ai=HeuristicAI()))
