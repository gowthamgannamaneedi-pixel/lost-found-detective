"""Unit tests for the agents and the workflow, without HTTP."""

from datetime import timedelta

import pytest

from app.agents import DETERMINISTIC_WEIGHT
from app.ai import HeuristicAI, Rank
from app.errors import ConflictError, InvalidCodeError, LockedError, NotFoundError
from app.models import AgentName, CaseCounts, Item, ItemStatus, MatchStatus, Notification, ReportIn
from app.storage import InMemoryRepository
from app.workflow import CountsCache, Workflow

from .conftest import NOW, found_form, lost_form

SECRET_ANSWER = ["metro card, golden retriever dog photo"]


@pytest.fixture
def wf(settings, repo):
    return Workflow(repo, HeuristicAI(), settings)


def file(wf, form):
    return wf.report(ReportIn.model_validate(form))


def verified(wf):
    """File a matching pair and verify the owner; return (lost, found, match, code)."""
    lost = file(wf, lost_form())
    found = file(wf, found_form())
    match = found.matches[0]
    wf.start_verification(match.id, lost.item)
    match, code = wf.submit_answers(match.id, lost.item, SECRET_ANSWER)
    return lost, found, match, code


def test_report_stores_item_and_credits_agents(wf, repo):
    lost = file(wf, lost_form())
    found = file(wf, found_form())
    assert repo.get_item(lost.item.id) is not None
    assert len(found.matches) == 1
    agents = [n.agent for n in repo.notifications_for_item(lost.item.id)]
    assert AgentName.INTAKE in agents
    assert AgentName.MATCHING in agents


def test_token_is_shown_once_and_stored_hashed(wf, repo):
    result = file(wf, lost_form())
    stored = repo.get_item(result.item.id)
    assert result.token not in stored.token_hash
    assert wf.authorize(result.item.id, result.token).id == result.item.id
    with pytest.raises(NotFoundError):
        wf.authorize(result.item.id, "wrong")


def test_only_the_owner_side_can_verify(wf):
    lost = file(wf, lost_form())
    found = file(wf, found_form())
    match = found.matches[0]
    with pytest.raises(NotFoundError):
        wf.start_verification(match.id, found.item)  # the finder cannot claim
    with pytest.raises(ConflictError):
        wf.submit_answers(match.id, lost.item, SECRET_ANSWER)  # must start first


def test_verification_questions_are_generated_once(wf):
    lost = file(wf, lost_form())
    match = file(wf, found_form()).matches[0]
    first = wf.start_verification(match.id, lost.item)
    again = wf.start_verification(match.id, lost.item)
    assert first.status is MatchStatus.VERIFYING
    assert again.questions == first.questions


def test_wrong_answers_count_down_then_reject(wf, settings):
    lost = file(wf, lost_form())
    match = file(wf, found_form()).matches[0]
    wf.start_verification(match.id, lost.item)
    for left in range(settings.max_verification_attempts - 1, 0, -1):
        match, code = wf.submit_answers(match.id, lost.item, ["no idea"])
        assert code is None
        assert f"{left} attempt" in match.feedback
    match, _ = wf.submit_answers(match.id, lost.item, ["no idea"])
    assert match.status is MatchStatus.REJECTED
    with pytest.raises(ConflictError):
        wf.start_verification(match.id, lost.item)


def test_handover_closes_both_items_and_rival_claims(wf, repo):
    lost, found, match, code = verified(wf)
    rival = file(wf, lost_form(contact_email="rival@example.com"))
    rival_match = next(m for m in repo.matches_for_item(found.item.id) if m.lost_id == rival.item.id)

    wf.confirm_pickup(match.id, found.item, code)

    assert repo.get_item(lost.item.id).status is ItemStatus.RECOVERED
    assert repo.get_item(found.item.id).status is ItemStatus.RECOVERED
    assert repo.get_match(rival_match.id).status is MatchStatus.REJECTED
    assert AgentName.RECOVERY in [n.agent for n in repo.notifications_for_item(found.item.id)]


def test_handover_needs_the_finder_and_the_right_code(wf):
    lost, found, match, _ = verified(wf)
    with pytest.raises(NotFoundError):
        wf.confirm_pickup(match.id, lost.item, "ABCDEFGH")  # the owner cannot confirm
    for _ in range(10):
        with pytest.raises(InvalidCodeError):
            wf.confirm_pickup(match.id, found.item, "ABCDEFGH")
    with pytest.raises(LockedError):
        wf.confirm_pickup(match.id, found.item, "ABCDEFGH")


def test_unverified_match_cannot_be_handed_over(wf):
    file(wf, lost_form())
    found = file(wf, found_form())
    with pytest.raises(ConflictError):
        wf.confirm_pickup(found.matches[0].id, found.item, "ABCDEFGH")


def test_verification_fails_once_found_item_is_gone(wf, repo):
    lost = file(wf, lost_form())
    found = file(wf, found_form())
    gone = repo.get_item(found.item.id)
    gone.status = ItemStatus.RECOVERED
    repo.update_item(gone)
    with pytest.raises(ConflictError):
        wf.start_verification(found.matches[0].id, lost.item)


def test_counts_cache_expires_and_invalidates():
    repo = InMemoryRepository()
    clock = [0.0]
    cache = CountsCache(repo, ttl_s=5, clock=lambda: clock[0])
    report = ReportIn.model_validate(lost_form())
    assert cache.get() == CaseCounts()

    repo.add_item(Item(**report.model_dump(), token_hash="a"))
    assert cache.get().open_lost == 0  # still cached
    clock[0] = 6
    assert cache.get().open_lost == 1  # expired and refreshed

    repo.add_item(Item(**report.model_dump(), token_hash="b"))
    cache.invalidate()
    assert cache.get().open_lost == 2


def test_stats_count_matches_and_reunions(wf):
    _, found, match, code = verified(wf)
    assert wf.counts.get() == CaseCounts(open_lost=1, open_found=1, matches=1, reunited=0)
    wf.confirm_pickup(match.id, found.item, code)
    assert wf.counts.get() == CaseCounts(open_lost=0, open_found=0, matches=1, reunited=1)


def test_reports_cannot_be_dated_in_the_future():
    tomorrow = (NOW + timedelta(days=1)).isoformat()
    with pytest.raises(ValueError, match="future"):
        ReportIn.model_validate(lost_form(occurred_at=tomorrow))


class ConfidentAI(HeuristicAI):
    """Re-ranks every candidate with full confidence and a reason."""

    def rerank(self, item, candidates):
        return [Rank(c.id, 1.0, "same wallet in the photo") for c in candidates]


def test_ai_rerank_is_blended_with_deterministic_score(settings, repo):
    plain = Workflow(InMemoryRepository(), HeuristicAI(), settings)
    file(plain, lost_form())
    baseline = file(plain, found_form()).matches[0].score

    wf = Workflow(repo, ConfidentAI(), settings)
    file(wf, lost_form())
    match = file(wf, found_form()).matches[0]
    assert match.score == pytest.approx(DETERMINISTIC_WEIGHT * baseline + (1 - DETERMINISTIC_WEIGHT), abs=0.01)
    assert match.reasons[0] == "same wallet in the photo"


def test_timeline_is_newest_first_even_within_one_clock_tick(repo):
    first = Notification(item_id="x", message="first", created_at=NOW)
    second = Notification(item_id="x", message="second", created_at=NOW)
    repo.add_notification(first)
    repo.add_notification(second)
    assert [n.message for n in repo.notifications_for_item("x")] == ["second", "first"]
