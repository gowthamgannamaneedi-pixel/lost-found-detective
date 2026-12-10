"""Every user-facing notification text, kept in one place for consistent wording."""

from __future__ import annotations

MAX_LISTED_DETAILS = 6


def report_read(attributes: list[str], *, has_photo: bool) -> str:
    """Intake: what the agent extracted from the report."""
    details = ", ".join(attributes[:MAX_LISTED_DETAILS]) or "the key details"
    source = "report and photo" if has_photo else "report"
    return f"Read your {source} and picked out: {details}."


NO_MATCH_YET = "Searched all open reports: no strong match yet. I'll check again whenever a new report arrives."


def match_for_owner(score: float) -> str:
    """Matching: tell the owner a likely match exists."""
    return f"Possible match found ({round(score * 100)}% confidence). Answer a few questions to prove it's yours."


def match_for_finder(score: float) -> str:
    """Matching: tell the finder an owner may have reported their item."""
    return f"An owner may have reported the item you found ({round(score * 100)}% confidence). We'll verify them first."


def questions_sent(count: int) -> str:
    """Verification: tell the finder a claimant is being quizzed."""
    return f"A claimant is answering {count} ownership questions built from your secret detail."


def verified_for_owner(finder_email: str) -> str:
    """Verification: share the finder's contact with the verified owner."""
    return f"Verified! Contact the finder at {finder_email} to arrange pickup and show them your pickup code."


def verified_for_finder(owner_email: str) -> str:
    """Verification: share the owner's contact with the finder."""
    return (
        f"The owner was verified. They'll contact you from {owner_email}. "
        "Ask for their pickup code and confirm it here when you hand the item over."
    )


CLAIM_REJECTED = "A claim on your item failed verification and was closed."
VERIFIED_FEEDBACK = "Ownership verified."
TOO_MANY_ATTEMPTS = "Verification failed too many times. This match is closed."
HANDED_OVER = "Item handed over. Case closed. Thank you!"
RETURNED_TO_OTHER = "The item was returned to someone else."


def attempts_left(left: int) -> str:
    """Verification: feedback after a wrong set of answers."""
    return f"Those answers didn't match. {left} attempt(s) left."
