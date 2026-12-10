/**
 * Cases saved on this device, so a reporter can reopen them without retyping the token.
 * @module store
 */

const STORE_KEY = "lfd.cases";
const MAX_SAVED_CASES = 20;

/**
 * @typedef {object} SavedCase
 * @property {string} id
 * @property {string} token
 * @property {string} title
 * @property {"lost"|"found"} kind
 */

/** @returns {SavedCase[]} newest first; empty if storage is unavailable. */
export function loadCases() {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY)) || [];
  } catch {
    return [];
  }
}

/**
 * Remember a case on this device (most recent first).
 * @param {SavedCase} entry
 */
export function saveCase(entry) {
  try {
    const cases = [entry, ...loadCases().filter((c) => c.id !== entry.id)];
    localStorage.setItem(STORE_KEY, JSON.stringify(cases.slice(0, MAX_SAVED_CASES)));
  } catch {
    // Storage unavailable (private mode): the token is still shown on screen.
  }
}
