/**
 * Pure rules of the recovery flow, kept apart from the DOM so they can be unit tested.
 * @module rules
 */

/**
 * @typedef {"claim"|"answer"|"handover"} NextAction
 * claim: the owner says "this is mine"; answer: the owner answers the ownership
 * questions; handover: the finder confirms the owner's pickup code.
 */

/**
 * What the viewer of a case can do next with one of its matches.
 * Only the owner (a "lost" report) claims and answers; only the finder confirms the handover.
 * @param {"lost"|"found"} viewerKind the kind of the viewer's own report
 * @param {string} matchStatus
 * @returns {NextAction|null} null when it is the other side's turn or the match is closed
 */
export function nextAction(viewerKind, matchStatus) {
  if (viewerKind === "lost" && matchStatus === "proposed") return "claim";
  if (viewerKind === "lost" && matchStatus === "verifying") return "answer";
  if (viewerKind === "found" && matchStatus === "verified") return "handover";
  return null;
}

/**
 * Format a date for a `datetime-local` input in the user's own time zone, e.g. "2026-12-10T14:05".
 * @param {Date} date
 * @returns {string}
 */
export function toLocalInputValue(date) {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return shifted.toISOString().slice(0, 16);
}

/**
 * A match score (0 to 1) as a whole percentage, clamped to 0–100.
 * @param {number} score
 * @returns {number}
 */
export const confidencePercent = (score) => Math.min(100, Math.max(0, Math.round(score * 100)));
