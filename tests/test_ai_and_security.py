from concurrent.futures import TimeoutError as FutureTimeout
from datetime import timedelta

from app.ai import GeminiAI, HeuristicAI, leaks_secret
from app.models import Category, Item, ItemKind
from app.security import RateLimiter, hash_secret, new_pickup_code, secret_matches, sniff_image

from .conftest import NOW

FOUND = Item(
    kind=ItemKind.FOUND,
    title="Black wallet",
    description="Black leather wallet",
    category=Category.WALLET,
    location_name="Library",
    occurred_at=NOW - timedelta(hours=2),
    contact_email="f@example.com",
    hidden_details="metro card and a golden retriever photo",
    token_hash="x",
)


def fake_gemini(answer):
    """A GeminiAI whose model call is replaced by `answer` (a value or an exception)."""
    ai = GeminiAI.__new__(GeminiAI)
    ai._fallback = HeuristicAI()

    def _ask(*_args, **_kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer

    ai._ask = _ask
    return ai


def test_heuristic_grade_needs_real_details():
    ai = HeuristicAI()
    assert ai.grade(FOUND, [], ["golden retriever photo, metro card"]).passed
    assert not ai.grade(FOUND, [], ["it is a black wallet"]).passed


def test_heuristic_questions_do_not_leak():
    assert not any(leaks_secret(q, FOUND) for q in HeuristicAI().questions(FOUND))


def test_gemini_questions_that_leak_are_dropped():
    ai = fake_gemini(
        {
            "items": [
                {"question": "Is there a golden retriever in it?", "answer": "golden retriever photo"},
                {"question": "What card is inside the wallet?", "answer": "a metro card"},
                {"question": "What photo is inside?", "answer": "golden retriever"},
            ]
        }
    )
    # The first two contain words from their own answers, so they are dropped.
    assert ai.questions(FOUND) == ["What photo is inside?"]


def test_gemini_questions_may_name_where_to_look():
    found = FOUND.model_copy(update={"hidden_details": "lock screen shows the Charminar"})
    ai = fake_gemini({"items": [{"question": "What is on the lock screen?", "answer": "the Charminar"}]})
    assert ai.questions(found) == ["What is on the lock screen?"]


def test_gemini_questions_all_leaky_fall_back():
    ai = fake_gemini({"items": [{"question": "Is there a metro card?", "answer": "metro card"}]})
    assert ai.questions(FOUND) == HeuristicAI().questions(FOUND)


def test_gemini_questions_without_answers_are_rejected():
    ai = fake_gemini({"items": [{"question": "What is inside?"}]})
    assert ai.questions(FOUND) == HeuristicAI().questions(FOUND)


def test_gemini_grade_requires_confidence():
    assert not fake_gemini({"passed": True, "confidence": 0.5}).grade(FOUND, [], ["x"]).passed
    assert fake_gemini({"passed": True, "confidence": 0.9}).grade(FOUND, [], ["x"]).passed


def test_gemini_rerank_ignores_unknown_ids_and_clamps():
    ai = fake_gemini({"ranks": [{"id": FOUND.id, "confidence": 3}, {"id": "evil", "confidence": 1}]})
    ranks = ai.rerank(FOUND, [FOUND])
    assert [(r.item_id, r.confidence) for r in ranks] == [(FOUND.id, 1.0)]


def test_gemini_failures_fall_back():
    ai = fake_gemini(FutureTimeout())
    assert ai.analyze(FOUND).summary == FOUND.title
    assert ai.rerank(FOUND, [FOUND]) == []
    assert ai.grade(FOUND, [], ["metro card golden retriever photo"]).passed


def test_gemini_analyze_cleans_output():
    ai = fake_gemini({"attributes": ["  Black ", "", "LEATHER"], "summary": "A wallet."})
    result = ai.analyze(FOUND)
    assert result.attributes == ["black", "leather"]
    assert result.summary == "A wallet."


def test_sniff_image():
    assert sniff_image(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert sniff_image(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert sniff_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert sniff_image(b"GIF89a") is None


def test_secrets():
    code = new_pickup_code()
    assert len(code) == 8 and code.isalnum() and code.isupper()
    assert secret_matches(code, hash_secret(code))
    assert not secret_matches("other", hash_secret(code))
    assert not secret_matches(None, hash_secret(code))


def test_rate_limiter_window():
    limiter = RateLimiter(per_minute=2)
    assert limiter.allow("ip", now=0)
    assert limiter.allow("ip", now=1)
    assert not limiter.allow("ip", now=2)
    assert limiter.allow("other", now=2)
    assert limiter.allow("ip", now=62)


def test_gemini_describe_cleans_output():
    ai = fake_gemini(
        {"title": "  Red   umbrella ", "category": "UMBRELLAS", "description": "Red folding umbrella, wooden handle"}
    )
    result = ai.describe(b"x", "image/png")
    assert result.title == "Red umbrella"
    assert result.category is Category.OTHER  # unknown category falls back


def test_gemini_describe_rejects_thin_or_failed_output():
    assert fake_gemini({"title": "x", "category": "bag", "description": "bag"}).describe(b"x", "image/png") is None
    assert fake_gemini(FutureTimeout()).describe(b"x", "image/png") is None


def test_failure_tracker_locks_and_expires():
    from app.security import FailureTracker

    tracker = FailureTracker(max_failures=3, window_s=60)
    for t in range(3):
        assert not tracker.locked("case:1", now=t)
        tracker.record("case:1", now=t)
    assert tracker.locked("case:1", now=5)
    assert not tracker.locked("case:2", now=5)  # other cases unaffected
    assert not tracker.locked("case:1", now=200)  # lockout expires
