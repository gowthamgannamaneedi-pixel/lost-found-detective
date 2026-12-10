"""The agentic workflow: intake -> matching -> verification -> notification -> recovery.

Each agent has one job and talks to the others only through the repository,
so every step is easy to test and to reason about.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .ai import AIProvider
from .config import Settings
from .matching import top_candidates
from .models import (
    Item,
    ItemKind,
    ItemStatus,
    Match,
    MatchStatus,
    Notification,
    ReportIn,
    utcnow,
)
from .security import FailureTracker, hash_secret, new_pickup_code, new_token, secret_matches
from .storage import Repository

log = logging.getLogger(__name__)

DETERMINISTIC_WEIGHT = 0.5
OPEN_MATCH_STATES = {MatchStatus.PROPOSED, MatchStatus.VERIFYING}


class WorkflowError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class IntakeAgent:
    """Turns a raw report (text + optional photo) into a structured item."""

    def __init__(self, ai: AIProvider) -> None:
        self.ai = ai

    def run(self, report: ReportIn, image: bytes | None, mime: str | None) -> tuple[Item, str]:
        token = new_token()
        item = Item(**report.model_dump(), token_hash=hash_secret(token))
        analysis = self.ai.analyze(item, image, mime)
        item.attributes = analysis.attributes
        item.ai_summary = analysis.summary
        return item, token


class MatchingAgent:
    """Finds likely counterparts: cheap scoring first, then model re-ranking."""

    def __init__(self, repo: Repository, ai: AIProvider, threshold: float) -> None:
        self.repo, self.ai, self.threshold = repo, ai, threshold

    def run(self, item: Item) -> list[Match]:
        pool = self.repo.list_items(kind=item.kind.opposite, status=ItemStatus.OPEN, limit=500)
        candidates = top_candidates(item, pool)
        if not candidates:
            return []
        ranks = {r.item_id: r for r in self.ai.rerank(item, [c for c, _ in candidates])}
        matches: list[Match] = []
        for other, score in candidates:
            final, reasons = score.total, list(score.reasons)
            rank = ranks.get(other.id)
            if rank is not None:
                final = DETERMINISTIC_WEIGHT * score.total + (1 - DETERMINISTIC_WEIGHT) * rank.confidence
                if rank.reason:
                    reasons.insert(0, rank.reason)
            if final < self.threshold:
                continue
            lost, found = (item, other) if item.kind is ItemKind.LOST else (other, item)
            match = Match(lost_id=lost.id, found_id=found.id, score=round(final, 3), reasons=reasons)
            self.repo.add_match(match)
            matches.append(match)
        return matches


class NotificationAgent:
    """Writes in-app notifications, readable only with the item's manage token."""

    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def send(self, item_id: str, message: str, agent: str = "system") -> None:
        self.repo.add_notification(Notification(item_id=item_id, message=message, agent=agent))
        log.info("notification from %s agent", agent, extra={"item_id": item_id})


class VerificationAgent:
    """Checks ownership with questions built from the finder's secret details."""

    def __init__(self, ai: AIProvider, max_attempts: int) -> None:
        self.ai, self.max_attempts = ai, max_attempts

    def questions_for(self, found: Item) -> list[str]:
        return self.ai.questions(found)

    def check(self, found: Item, match: Match, answers: list[str]) -> bool:
        return self.ai.grade(found, match.questions, answers).passed


@dataclass
class ReportResult:
    item: Item
    token: str
    matches: list[Match]


class Workflow:
    """Coordinates the agents. The API layer only talks to this class."""

    def __init__(self, repo: Repository, ai: AIProvider, settings: Settings) -> None:
        self.repo = repo
        self.intake = IntakeAgent(ai)
        self.matcher = MatchingAgent(repo, ai, settings.match_threshold)
        self.verifier = VerificationAgent(ai, settings.max_verification_attempts)
        self.notifier = NotificationAgent(repo)
        self.failures = FailureTracker()

    # ----- access control -------------------------------------------------
    def authorize(self, item_id: str, token: str | None) -> Item:
        key = f"case:{item_id}"
        if self.failures.locked(key):
            raise WorkflowError(429, "Too many wrong tokens for this case. Try again in 15 minutes.")
        item = self.repo.get_item(item_id)
        if item is None or not secret_matches(token, item.token_hash):
            self.failures.record(key)
            # Same answer for "no such item" and "wrong token": no enumeration.
            raise WorkflowError(404, "Item not found or token invalid.")
        return item

    def _match_for(self, match_id: str, item: Item, side: str) -> Match:
        match = self.repo.get_match(match_id)
        if match is None or getattr(match, side) != item.id:
            raise WorkflowError(404, "Match not found.")
        return match

    # ----- steps ----------------------------------------------------------
    def report(self, report: ReportIn, image: bytes | None = None, mime: str | None = None) -> ReportResult:
        item, token = self.intake.run(report, image, mime)
        self.repo.add_item(item)
        matches = self.matcher.run(item)
        details = ", ".join(item.attributes[:6]) or "the key details"
        source = "report and photo" if image else "report"
        self.notifier.send(item.id, f"Read your {source} and picked out: {details}.", agent="intake")
        for match in matches:
            self._announce_match(match)
        if not matches:
            self.notifier.send(
                item.id,
                "Searched all open reports: no strong match yet. I'll check again whenever a new report arrives.",
                agent="matching",
            )
        return ReportResult(item, token, matches)

    def _announce_match(self, match: Match) -> None:
        pct = round(match.score * 100)
        self.notifier.send(
            match.lost_id,
            f"Possible match found ({pct}% confidence). Answer a few questions to prove it's yours.",
            agent="matching",
        )
        self.notifier.send(
            match.found_id,
            f"An owner may have reported the item you found ({pct}% confidence). We'll verify them first.",
            agent="matching",
        )

    def start_verification(self, match_id: str, lost: Item) -> Match:
        match = self._match_for(match_id, lost, "lost_id")
        if match.status not in OPEN_MATCH_STATES:
            raise WorkflowError(409, f"This match is already {match.status.value}.")
        if not match.questions:
            found = self.repo.get_item(match.found_id)
            if found is None or found.status is not ItemStatus.OPEN:
                raise WorkflowError(409, "This found item is no longer available.")
            match.questions = self.verifier.questions_for(found)
            match.status = MatchStatus.VERIFYING
            self.notifier.send(
                found.id,
                f"A claimant is answering {len(match.questions)} ownership questions built from your secret detail.",
                agent="verification",
            )
            match.updated_at = utcnow()
            self.repo.update_match(match)
        return match

    def submit_answers(self, match_id: str, lost: Item, answers: list[str]) -> tuple[Match, str | None]:
        match = self._match_for(match_id, lost, "lost_id")
        if match.status is not MatchStatus.VERIFYING:
            raise WorkflowError(409, "Start verification first.")
        found = self.repo.get_item(match.found_id)
        if found is None or found.status is not ItemStatus.OPEN:
            raise WorkflowError(409, "This found item is no longer available.")

        match.updated_at = utcnow()
        if self.verifier.check(found, match, answers):
            code = new_pickup_code()
            match.status = MatchStatus.VERIFIED
            match.pickup_code_hash = hash_secret(code)
            match.feedback = "Ownership verified."
            self.repo.update_match(match)
            self.notifier.send(
                lost.id,
                f"Verified! Contact the finder at {found.contact_email} to arrange pickup "
                "and show them your pickup code.",
                agent="verification",
            )
            self.notifier.send(
                found.id,
                f"The owner was verified. They'll contact you from {lost.contact_email}. "
                "Ask for their pickup code and confirm it here when you hand the item over.",
                agent="verification",
            )
            return match, code

        match.attempts += 1
        left = self.verifier.max_attempts - match.attempts
        if left <= 0:
            match.status = MatchStatus.REJECTED
            match.feedback = "Verification failed too many times. This match is closed."
            self.notifier.send(
                found.id, "A claim on your item failed verification and was closed.", agent="verification"
            )
        else:
            match.feedback = f"Those answers didn't match. {left} attempt(s) left."
        self.repo.update_match(match)
        return match, None

    def confirm_pickup(self, match_id: str, found: Item, code: str) -> Match:
        match = self._match_for(match_id, found, "found_id")
        if match.status is not MatchStatus.VERIFIED:
            raise WorkflowError(409, "Only verified matches can be handed over.")
        key = f"pickup:{match.id}"
        if self.failures.locked(key):
            raise WorkflowError(429, "Too many wrong pickup codes. Try again in 15 minutes.")
        if not secret_matches(code, match.pickup_code_hash):
            self.failures.record(key)
            raise WorkflowError(400, "That pickup code is not correct.")

        match.status = MatchStatus.RECOVERED
        match.updated_at = utcnow()
        self.repo.update_match(match)
        for item_id in (match.lost_id, match.found_id):
            item = self.repo.get_item(item_id)
            if item is not None:
                item.status = ItemStatus.RECOVERED
                self.repo.update_item(item)
                self.notifier.send(item_id, "Item handed over. Case closed. Thank you!", agent="recovery")
            for other in self.repo.matches_for_item(item_id):
                if other.id != match.id and other.status in OPEN_MATCH_STATES:
                    other.status = MatchStatus.REJECTED
                    other.feedback = "The item was returned to someone else."
                    self.repo.update_match(other)
        return match
