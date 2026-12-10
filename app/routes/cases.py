"""A reporter's private case: matches, verification and handover. Every route needs the manage token."""

from __future__ import annotations

from fastapi import APIRouter

from ..dependencies import TokenHeader, WorkflowDep
from ..models import AnswersIn, ItemKind, PickupIn, PublicItem
from ..schemas import AnswersOut, CaseMatchOut, CaseOut, NotificationOut, PickupOut, VerificationOut

router = APIRouter(prefix="/api/cases/{item_id}")


@router.get("")
def get_case(wf: WorkflowDep, item_id: str, token: TokenHeader = None) -> CaseOut:
    """The reporter's private case view: matches and agent activity."""
    me = wf.authorize(item_id, token)
    matches = []
    for match in wf.repo.matches_for_item(me.id):
        other_id = match.found_id if me.kind is ItemKind.LOST else match.lost_id
        matches.append(CaseMatchOut.build(match, me, wf.repo.get_item(other_id)))
    notes = [NotificationOut.of(n) for n in wf.repo.notifications_for_item(me.id)]
    return CaseOut(item=PublicItem.of(me), matches=matches, notifications=notes)


@router.post("/matches/{match_id}/verify")
def start_verification(wf: WorkflowDep, item_id: str, match_id: str, token: TokenHeader = None) -> VerificationOut:
    """Owner claims a match and receives ownership questions."""
    match = wf.start_verification(match_id, wf.authorize(item_id, token))
    return VerificationOut(status=match.status, questions=match.questions)


@router.post("/matches/{match_id}/answers")
def submit_answers(
    wf: WorkflowDep, item_id: str, match_id: str, body: AnswersIn, token: TokenHeader = None
) -> AnswersOut:
    """Owner answers the questions; a pickup code is returned when verified."""
    match, code = wf.submit_answers(match_id, wf.authorize(item_id, token), body.answers)
    return AnswersOut(status=match.status, feedback=match.feedback, pickup_code=code)


@router.post("/matches/{match_id}/pickup")
def confirm_pickup(
    wf: WorkflowDep, item_id: str, match_id: str, body: PickupIn, token: TokenHeader = None
) -> PickupOut:
    """Finder confirms the handover with the owner's pickup code."""
    match = wf.confirm_pickup(match_id, wf.authorize(item_id, token), body.pickup_code)
    return PickupOut(status=match.status)
