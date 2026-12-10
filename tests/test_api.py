from datetime import timedelta

from app.ai import HeuristicAI

from .conftest import NOW, found_form, lost_form

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def report(client, form, files=None):
    response = client.post("/api/items", data=form, files=files)
    assert response.status_code == 201, response.text
    return response.json()


def case(client, item_id, token):
    return client.get(f"/api/cases/{item_id}", headers={"X-Manage-Token": token})


def test_health_and_index(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    page = client.get("/")
    assert page.status_code == 200
    assert "Lost &amp; Found Detective" in page.text


def test_security_headers_present(client):
    headers = client.get("/api/info").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["cache-control"] == "no-store"


def test_public_views_hide_private_fields(client):
    found = report(client, found_form())
    listed = client.get("/api/items").json()
    single = client.get(f"/api/items/{found['item']['id']}").json()
    for view in (found["item"], listed[0], single):
        assert "contact_email" not in view
        assert "hidden_details" not in view
        assert "token_hash" not in view


def test_case_requires_correct_token(client):
    lost = report(client, lost_form())
    item_id = lost["item"]["id"]
    assert case(client, item_id, "wrong").status_code == 404
    assert client.get(f"/api/cases/{item_id}").status_code == 404
    assert case(client, item_id, lost["manage_token"]).status_code == 200


def test_full_recovery_flow(client):
    lost = report(client, lost_form())
    found = report(client, found_form())
    assert found["matches"] == 1

    lost_case = case(client, lost["item"]["id"], lost["manage_token"]).json()
    match = lost_case["matches"][0]
    assert match["status"] == "proposed"
    assert match["counterpart"]["id"] == found["item"]["id"]

    base = f"/api/cases/{lost['item']['id']}/matches/{match['id']}"
    lost_auth = {"X-Manage-Token": lost["manage_token"]}

    started = client.post(f"{base}/verify", headers=lost_auth).json()
    assert started["status"] == "verifying"
    assert started["questions"]

    wrong = client.post(f"{base}/answers", headers=lost_auth, json={"answers": ["no idea"]}).json()
    assert wrong["pickup_code"] is None
    assert "attempt" in wrong["feedback"]

    right = client.post(
        f"{base}/answers",
        headers=lost_auth,
        json={"answers": ["a metro card", "photo of my golden retriever dog"]},
    ).json()
    assert right["status"] == "verified"
    code = right["pickup_code"]
    assert code and len(code) == 8

    # The owner now sees the finder's email, and vice versa.
    lost_notes = case(client, lost["item"]["id"], lost["manage_token"]).json()["notifications"]
    assert any("finder@example.com" in n["message"] for n in lost_notes)

    pickup = f"/api/cases/{found['item']['id']}/matches/{match['id']}/pickup"
    finder_auth = {"X-Manage-Token": found["manage_token"]}
    # The lost owner cannot confirm the handover themselves.
    assert (
        client.post(
            f"/api/cases/{lost['item']['id']}/matches/{match['id']}/pickup",
            headers=lost_auth,
            json={"pickup_code": code},
        ).status_code
        == 404
    )
    assert client.post(pickup, headers=finder_auth, json={"pickup_code": "ZZZZZZZZ"}).status_code == 400
    done = client.post(pickup, headers=finder_auth, json={"pickup_code": code})
    assert done.json()["status"] == "recovered"

    # Recovered items disappear from the public list.
    assert client.get("/api/items").json() == []


def test_too_many_wrong_answers_rejects_match(client):
    lost = report(client, lost_form())
    report(client, found_form())
    match = case(client, lost["item"]["id"], lost["manage_token"]).json()["matches"][0]
    base = f"/api/cases/{lost['item']['id']}/matches/{match['id']}"
    auth = {"X-Manage-Token": lost["manage_token"]}
    client.post(f"{base}/verify", headers=auth)
    for _ in range(3):
        result = client.post(f"{base}/answers", headers=auth, json={"answers": ["guess"]}).json()
    assert result["status"] == "rejected"
    assert client.post(f"{base}/answers", headers=auth, json={"answers": ["x"]}).status_code == 409


def test_answers_before_verify_conflict(client):
    lost = report(client, lost_form())
    report(client, found_form())
    match = case(client, lost["item"]["id"], lost["manage_token"]).json()["matches"][0]
    response = client.post(
        f"/api/cases/{lost['item']['id']}/matches/{match['id']}/answers",
        headers={"X-Manage-Token": lost["manage_token"]},
        json={"answers": ["metro card"]},
    )
    assert response.status_code == 409


def test_unrelated_items_do_not_match(client):
    report(client, lost_form())
    phone = found_form(
        title="Android phone",
        description="Cracked screen Samsung phone in a green case",
        category="electronics",
        latitude="12.97",
        longitude="77.59",
        location_name="Bus stand",
    )
    assert report(client, phone)["matches"] == 0


def test_validation_errors(client):
    bad = client.post("/api/items", data=lost_form(contact_email="not-an-email", title="x"))
    assert bad.status_code == 422
    fields = {e["field"] for e in bad.json()["detail"]}
    assert {"title", "contact_email"} <= fields

    future = client.post("/api/items", data=lost_form(occurred_at=(NOW + timedelta(days=2)).isoformat()))
    assert future.status_code == 422

    no_secret = client.post("/api/items", data=found_form(hidden_details=""))
    assert no_secret.status_code == 422

    half_coords = client.post("/api/items", data=lost_form(longitude=""))
    assert half_coords.status_code == 422


def test_image_upload_checks(client, settings):
    ok = client.post("/api/items", data=lost_form(), files={"image": ("w.png", PNG, "image/png")})
    assert ok.status_code == 201

    fake = client.post("/api/items", data=lost_form(), files={"image": ("w.png", b"<script>", "image/png")})
    assert fake.status_code == 415

    big = b"\xff\xd8\xff" + b"\x00" * settings.max_upload_bytes
    too_big = client.post("/api/items", data=lost_form(), files={"image": ("w.jpg", big, "image/jpeg")})
    assert too_big.status_code == 413


def test_search_filters(client):
    report(client, lost_form())
    report(client, found_form(title="Silver keys", description="Bunch of silver keys on a ring", category="keys"))
    assert len(client.get("/api/items", params={"kind": "lost"}).json()) == 1
    keys = client.get("/api/items", params={"q": "silver keys"}).json()
    assert [i["title"] for i in keys] == ["Silver keys"]
    assert client.get("/api/items", params={"kind": "nope"}).status_code == 422


def test_rate_limit(settings, repo):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from app.ai import HeuristicAI
    from app.main import create_app

    limited = TestClient(create_app(settings=replace(settings, rate_limit_per_minute=2), repo=repo, ai=HeuristicAI()))
    codes = [limited.post("/api/items", data=lost_form()).status_code for _ in range(3)]
    assert codes == [201, 201, 429]


class DescribingAI(HeuristicAI):
    """Heuristic AI that can also 'read' photos, for autofill tests."""

    name = "fake-gemini"

    def describe(self, image, mime):
        from app.ai import Description
        from app.models import Category

        return Description("Blue water bottle", Category.OTHER, "Blue steel bottle with a dent near the cap")


def test_autofill_returns_suggestions(settings, repo):
    from fastapi.testclient import TestClient

    from app.main import create_app

    client = TestClient(create_app(settings=settings, repo=repo, ai=DescribingAI()))
    response = client.post("/api/autofill", files={"image": ("b.png", PNG, "image/png")})
    assert response.status_code == 200
    assert response.json() == {
        "title": "Blue water bottle",
        "category": "other",
        "description": "Blue steel bottle with a dent near the cap",
    }
    assert repo.list_items() == []  # nothing is stored


def test_autofill_unavailable_without_model(client):
    response = client.post("/api/autofill", files={"image": ("b.png", PNG, "image/png")})
    assert response.status_code == 503


def test_autofill_rejects_non_images(client):
    response = client.post("/api/autofill", files={"image": ("b.png", b"not an image", "image/png")})
    assert response.status_code == 415
    assert client.post("/api/autofill").status_code == 422


def test_stats_follow_the_case_lifecycle(client):
    assert client.get("/api/stats").json() == {"open_lost": 0, "open_found": 0, "matches": 0, "reunited": 0}
    lost = report(client, lost_form())
    found = report(client, found_form())
    assert client.get("/api/stats").json() == {"open_lost": 1, "open_found": 1, "matches": 1, "reunited": 0}

    match = case(client, lost["item"]["id"], lost["manage_token"]).json()["matches"][0]
    base = f"/api/cases/{lost['item']['id']}/matches/{match['id']}"
    auth = {"X-Manage-Token": lost["manage_token"]}
    client.post(f"{base}/verify", headers=auth)
    answers = {"answers": ["metro card, golden retriever dog photo"]}
    code = client.post(f"{base}/answers", headers=auth, json=answers).json()["pickup_code"]
    client.post(
        f"/api/cases/{found['item']['id']}/matches/{match['id']}/pickup",
        headers={"X-Manage-Token": found["manage_token"]},
        json={"pickup_code": code},
    )
    assert client.get("/api/stats").json() == {"open_lost": 0, "open_found": 0, "matches": 1, "reunited": 1}


def test_wrong_tokens_lock_the_case_temporarily(client):
    lost = report(client, lost_form())
    item_id = lost["item"]["id"]
    for _ in range(10):
        assert case(client, item_id, "wrong-token").status_code == 404
    locked = case(client, item_id, lost["manage_token"])
    assert locked.status_code == 429  # even the right token waits out the lockout


def test_wrong_pickup_codes_lock_the_handover(client):
    lost = report(client, lost_form())
    found = report(client, found_form())
    match = case(client, lost["item"]["id"], lost["manage_token"]).json()["matches"][0]
    auth = {"X-Manage-Token": lost["manage_token"]}
    base = f"/api/cases/{lost['item']['id']}/matches/{match['id']}"
    client.post(f"{base}/verify", headers=auth)
    answers = {"answers": ["metro card, golden retriever dog photo"]}
    code = client.post(f"{base}/answers", headers=auth, json=answers).json()["pickup_code"]
    pickup = f"/api/cases/{found['item']['id']}/matches/{match['id']}/pickup"
    finder = {"X-Manage-Token": found["manage_token"]}
    for _ in range(10):
        assert client.post(pickup, headers=finder, json={"pickup_code": "WRONG123"}).status_code == 400
    assert client.post(pickup, headers=finder, json={"pickup_code": code}).status_code == 429


def test_oversized_request_rejected_before_reading(client, settings):
    too_big = str(settings.max_upload_bytes + 10**6)
    response = client.post("/api/items", content=b"x", headers={"Content-Length": too_big})
    assert response.status_code == 413


def test_agent_timeline_names_each_agent(client):
    lost = report(client, lost_form())
    report(client, found_form())
    notes = case(client, lost["item"]["id"], lost["manage_token"]).json()["notifications"]
    agents = {n["agent"] for n in notes}
    assert {"intake", "matching"} <= agents


def test_responses_are_compressed_and_assets_cached(client):
    listing = client.get("/api/items", headers={"Accept-Encoding": "gzip"})
    assert listing.headers["Cache-Control"] == "no-store"
    big = client.get("/static/js/report.js?v=8", headers={"Accept-Encoding": "gzip"})
    assert big.headers.get("Content-Encoding") == "gzip"
    assert "immutable" in big.headers["Cache-Control"]
