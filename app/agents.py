"""The five agents of the recovery workflow.

intake -> matching -> verification -> recovery, with notification used by all.
Each agent has one job, depends only on the repository and the AI provider,
and can be tested on its own. `app.workflow.Workflow` wires them together.
"""

from __future__ import annotations

import logging

from . import messages
from .ai import AIProvider
from .errors import InvalidCodeError, LockedError
from .matching import top_candidates
from .models import (
    AgentName,
    Item,
    ItemKind,
    ItemStatus,
    Match,
    MatchStatus,
    Notification,
    ReportIn,
)
from .security import FailureTracker, hash_secret, new_pickup_code, new_token, secret_matches
from .storage import Repository

log = logging.getLogger(__name__)

DETERMINISTIC_WEIGHT = 0.5
"""Share of the final match score from deterministic scoring; the rest comes from the AI re-rank."""

CANDIDATE_POOL_SIZE = 500


class NotificationAgent:
    """Writes in-app notifications, readable only with the item's manage token."""

    def __init__(self, repo: Repository) -> None:
        """Create an agent that stores notifications in `repo`."""
        self.repo = repo

    def send(self, item_id: str, message: str, agent: AgentName) -> None:
        """Add `message` to the case inbox of `item_id`, credited to `agent`."""
        self.repo.add_notification(Notification(item_id=item_id, message=message, agent=agent))
        log.info("notification from %s agent", agent.value, extra={"item_id": item_id})


class IntakeAgent:
    """Turns a raw report (text and optional photo) into a structured, stored item."""

    def __init__(self, repo: Repository, ai: AIProvider, notifier: NotificationAgent) -> None:
        """Create the agent."""
        self.repo, self.ai, self.notifier = repo, ai, notifier

    def run(self, report: ReportIn, image: bytes | None, mime: str | None) -> tuple[Item, str]:
        """Store the report with AI-extracted attributes; return the item and its one-time manage token."""
        token = new_token()
        item = Item(**report.model_dump(), token_hash=hash_secret(token))
        analysis = self.ai.analyze(item, image, mime)
        item.attributes = analysis.attributes
        item.ai_summary = analysis.summary
        self.repo.add_item(item)
        self.notifier.send(
            item.id, messages.report_read(item.attributes, has_photo=image is not None), AgentName.INTAKE
        )
        return item, token


class MatchingAgent:
    """Finds likely counterparts: cheap scoring of every open item, then AI re-ranking of the best few."""

    def __init__(self, repo: Repository, ai: AIProvider, notifier: NotificationAgent, threshold: float) -> None:
        """Create the agent; matches scoring below `threshold` are discarded."""
        self.repo, self.ai, self.notifier, self.threshold = repo, ai, notifier, threshold

    def run(self, item: Item) -> list[Match]:
        """Store and announce every match for a new item that clears the threshold."""
        matches = [self._save(item, other, score, reasons) for other, score, reasons in self._ranked(item)]
        for match in matches:
            self.notifier.send(match.lost_id, messages.match_for_owner(match.score), AgentName.MATCHING)
            self.notifier.send(match.found_id, messages.match_for_finder(match.score), AgentName.MATCHING)
        if not matches:
            self.notifier.send(item.id, messages.NO_MATCH_YET, AgentName.MATCHING)
        return matches

    def _ranked(self, item: Item) -> list[tuple[Item, float, list[str]]]:
        pool = self.repo.list_items(kind=item.kind.opposite, status=ItemStatus.OPEN, limit=CANDIDATE_POOL_SIZE)
        candidates = top_candidates(item, pool)
        if not candidates:
            return []
        ranks = {r.item_id: r for r in self.ai.rerank(item, [other for other, _ in candidates])}
        ranked: list[tuple[Item, float, list[str]]] = []
        for other, score in candidates:
            final, reasons = score.total, list(score.reasons)
            rank = ranks.get(other.id)
            if rank is not None:
                final = DETERMINISTIC_WEIGHT * score.total + (1 - DETERMINISTIC_WEIGHT) * rank.confidence
                if rank.reason:
                    reasons.insert(0, rank.reason)
            if final >= self.threshold:
                ranked.append((other, final, reasons))
        return ranked

    def _save(self, item: Item, other: Item, score: float, reasons: list[str]) -> Match:
        lost, found = (item, other) if item.kind is ItemKind.LOST else (other, item)
        match = Match(lost_id=lost.id, found_id=found.id, score=round(score, 3), reasons=reasons)
        self.repo.add_match(match)
        return match


class VerificationAgent:
    """Checks ownership with questions built from the finder's secret details."""

    def __init__(self, repo: Repository, ai: AIProvider, notifier: NotificationAgent, max_attempts: int) -> None:
        """Create the agent; a claim is closed after `max_attempts` wrong answer sets."""
        self.repo, self.ai, self.notifier, self.max_attempts = repo, ai, notifier, max_attempts

    def begin(self, match: Match, found: Item) -> Match:
        """Generate the ownership questions once and move the match into verification."""
        if match.questions:
            return match
        match.questions = self.ai.questions(found)
        match.status = MatchStatus.VERIFYING
        match.touch()
        self.repo.update_match(match)
        self.notifier.send(found.id, messages.questions_sent(len(match.questions)), AgentName.VERIFICATION)
        return match

    def evaluate(self, match: Match, lost: Item, found: Item, answers: list[str]) -> str | None:
        """Grade the answers. On success return a new pickup code; otherwise count the attempt."""
        match.touch()
        if self.ai.grade(found, match.questions, answers).passed:
            code = new_pickup_code()
            match.status = MatchStatus.VERIFIED
            match.pickup_code_hash = hash_secret(code)
            match.feedback = messages.VERIFIED_FEEDBACK
            self.repo.update_match(match)
            self.notifier.send(lost.id, messages.verified_for_owner(found.contact_email), AgentName.VERIFICATION)
            self.notifier.send(found.id, messages.verified_for_finder(lost.contact_email), AgentName.VERIFICATION)
            return code

        match.attempts += 1
        left = self.max_attempts - match.attempts
        if left > 0:
            match.feedback = messages.attempts_left(left)
        else:
            match.status = MatchStatus.REJECTED
            match.feedback = messages.TOO_MANY_ATTEMPTS
            self.notifier.send(found.id, messages.CLAIM_REJECTED, AgentName.VERIFICATION)
        self.repo.update_match(match)
        return None


class RecoveryAgent:
    """Closes the case when the finder confirms the owner's pickup code."""

    def __init__(self, repo: Repository, notifier: NotificationAgent, failures: FailureTracker) -> None:
        """Create the agent; `failures` locks a handover after too many wrong codes."""
        self.repo, self.notifier, self.failures = repo, notifier, failures

    def hand_over(self, match: Match, code: str) -> Match:
        """Check the pickup code, mark both items recovered and close rival claims."""
        key = f"pickup:{match.id}"
        if self.failures.locked(key):
            raise LockedError("Too many wrong pickup codes. Try again in 15 minutes.")
        if not secret_matches(code, match.pickup_code_hash):
            self.failures.record(key)
            raise InvalidCodeError("That pickup code is not correct.")

        match.status = MatchStatus.RECOVERED
        match.touch()
        self.repo.update_match(match)
        for item_id in (match.lost_id, match.found_id):
            self._close_item(item_id)
            self._close_rivals(item_id, keep=match.id)
        return match

    def _close_item(self, item_id: str) -> None:
        item = self.repo.get_item(item_id)
        if item is None:
            return
        item.status = ItemStatus.RECOVERED
        self.repo.update_item(item)
        self.notifier.send(item_id, messages.HANDED_OVER, AgentName.RECOVERY)

    def _close_rivals(self, item_id: str, keep: str) -> None:
        for other in self.repo.matches_for_item(item_id):
            if other.id != keep and other.status.is_open:
                other.status = MatchStatus.REJECTED
                other.feedback = messages.RETURNED_TO_OTHER
                other.touch()
                self.repo.update_match(other)
