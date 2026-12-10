"""Coordinates the agents. The API layer talks only to `Workflow`."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from .agents import IntakeAgent, MatchingAgent, NotificationAgent, RecoveryAgent, VerificationAgent
from .ai import AIProvider
from .config import Settings
from .errors import ConflictError, LockedError, NotFoundError
from .models import CaseCounts, Item, ItemStatus, Match, MatchStatus, ReportIn
from .security import FailureTracker, secret_matches
from .storage import Repository

STATS_TTL_S = 5.0


@dataclass(frozen=True)
class ReportResult:
    """Outcome of filing a report: the stored item, its one-time token and any matches."""

    item: Item
    token: str
    matches: list[Match]


class AccessGuard:
    """Checks manage tokens, locking a case after repeated wrong guesses."""

    def __init__(self, repo: Repository, failures: FailureTracker) -> None:
        """Create a guard over `repo` that records wrong guesses in `failures`."""
        self.repo, self.failures = repo, failures

    def authorize(self, item_id: str, token: str | None) -> Item:
        """Return the item if `token` is its manage token.

        A missing item and a wrong token give the same error, so ids cannot be probed.
        """
        key = f"case:{item_id}"
        if self.failures.locked(key):
            raise LockedError("Too many wrong tokens for this case. Try again in 15 minutes.")
        item = self.repo.get_item(item_id)
        if item is None or not secret_matches(token, item.token_hash):
            self.failures.record(key)
            raise NotFoundError("Item not found or token invalid.")
        return item


class CountsCache:
    """Case-board totals, cached briefly so frequent polling stays cheap."""

    def __init__(
        self, repo: Repository, ttl_s: float = STATS_TTL_S, clock: Callable[[], float] = time.monotonic
    ) -> None:
        """Cache `repo.counts()` for `ttl_s` seconds."""
        self.repo, self.ttl_s, self.clock = repo, ttl_s, clock
        self._value: CaseCounts | None = None
        self._at = 0.0

    def get(self) -> CaseCounts:
        """Return cached totals, refreshing them when stale."""
        now = self.clock()
        if self._value is None or now - self._at > self.ttl_s:
            self._value, self._at = self.repo.counts(), now
        return self._value

    def invalidate(self) -> None:
        """Forget the cached totals after a change."""
        self._value = None


class Workflow:
    """Runs each step of a case through the right agent and enforces who may do what."""

    def __init__(self, repo: Repository, ai: AIProvider, settings: Settings) -> None:
        """Wire the agents to shared storage, AI provider and settings."""
        failures = FailureTracker()
        notifier = NotificationAgent(repo)
        self.repo, self.ai, self.settings = repo, ai, settings
        self.guard = AccessGuard(repo, failures)
        self.counts = CountsCache(repo)
        self.intake = IntakeAgent(repo, ai, notifier)
        self.matcher = MatchingAgent(repo, ai, notifier, settings.match_threshold)
        self.verifier = VerificationAgent(repo, ai, notifier, settings.max_verification_attempts)
        self.recovery = RecoveryAgent(repo, notifier, failures)

    def authorize(self, item_id: str, token: str | None) -> Item:
        """Return the caller's own item, or raise if the token is wrong."""
        return self.guard.authorize(item_id, token)

    def report(self, report: ReportIn, image: bytes | None = None, mime: str | None = None) -> ReportResult:
        """File a report, then search for matches right away."""
        item, token = self.intake.run(report, image, mime)
        matches = self.matcher.run(item)
        self.counts.invalidate()
        return ReportResult(item, token, matches)

    def start_verification(self, match_id: str, lost: Item) -> Match:
        """Owner says "this is mine": hand them the ownership questions."""
        match = self._own_match(match_id, lost.id, side="lost")
        if not match.status.is_open:
            raise ConflictError(f"This match is already {match.status.value}.")
        return self.verifier.begin(match, self._open_found_item(match))

    def submit_answers(self, match_id: str, lost: Item, answers: list[str]) -> tuple[Match, str | None]:
        """Grade the owner's answers; return the match and, if verified, the pickup code."""
        match = self._own_match(match_id, lost.id, side="lost")
        if match.status is not MatchStatus.VERIFYING:
            raise ConflictError("Start verification first.")
        code = self.verifier.evaluate(match, lost, self._open_found_item(match), answers)
        return match, code

    def confirm_pickup(self, match_id: str, found: Item, code: str) -> Match:
        """Finder enters the owner's pickup code to close the case."""
        match = self._own_match(match_id, found.id, side="found")
        if match.status is not MatchStatus.VERIFIED:
            raise ConflictError("Only verified matches can be handed over.")
        match = self.recovery.hand_over(match, code)
        self.counts.invalidate()
        return match

    def _own_match(self, match_id: str, item_id: str, side: str) -> Match:
        match = self.repo.get_match(match_id)
        owner = None if match is None else (match.lost_id if side == "lost" else match.found_id)
        if match is None or owner != item_id:
            raise NotFoundError("Match not found.")
        return match

    def _open_found_item(self, match: Match) -> Item:
        found = self.repo.get_item(match.found_id)
        if found is None or found.status is not ItemStatus.OPEN:
            raise ConflictError("This found item is no longer available.")
        return found
