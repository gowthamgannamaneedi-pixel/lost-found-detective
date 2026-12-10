/**
 * The live case board: totals that refresh in the background.
 * @module board
 */

import { api } from "./api.js";
import { $, prefersReducedMotion, replayAnimation } from "./dom.js";

const REFRESH_MS = 20_000;
const COUNT_ANIMATION_MS = 700;

/** @type {Record<string, number>} */
const shown = {};

/**
 * Animate a number from `from` to `to` (instant when motion is reduced).
 * @param {HTMLElement} node
 * @param {number} from
 * @param {number} to
 */
function countTo(node, from, to) {
  if (prefersReducedMotion() || from === to) {
    node.textContent = String(to);
    return;
  }
  const start = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - start) / COUNT_ANIMATION_MS);
    const eased = 1 - (1 - t) ** 3;
    node.textContent = String(Math.round(from + (to - from) * eased));
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/** Fetch the latest totals and update every tile. Failures are ignored: the board is optional. */
export async function refreshStats() {
  try {
    const stats = await api("/api/stats");
    for (const node of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll("[data-stat]"))) {
      const key = node.dataset.stat;
      const value = Number(stats[key]) || 0;
      const before = shown[key];
      countTo(node, before ?? 0, value);
      if (before !== undefined && before !== value) replayAnimation(node.closest(".tile"), "bump");
      shown[key] = value;
    }
    $("#board-updated").textContent = `Updated ${new Date().toLocaleTimeString(undefined, { timeStyle: "short" })}`;
  } catch {
    // Keep the last numbers on screen.
  }
}

/** Load the board now, then refresh it while the page is visible. */
export function startBoard() {
  refreshStats();
  setInterval(() => {
    if (!document.hidden) refreshStats();
  }, REFRESH_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshStats();
  });
}
