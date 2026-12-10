/**
 * Accessible tabs (WAI-ARIA tabs pattern): click, arrow keys, Home and End.
 * @module tabs
 */

/** @returns {HTMLElement[]} the tab buttons, in order */
const tabs = () => [.../** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('[role="tab"]'))];

/** @type {Record<string, () => void>} */
let onShow = {};

/**
 * Show a tab's panel and hide the others.
 * @param {HTMLElement} tab
 * @param {{focus?: boolean}} [options]
 */
export function selectTab(tab, { focus = true } = {}) {
  for (const other of tabs()) {
    const selected = other === tab;
    other.setAttribute("aria-selected", String(selected));
    other.tabIndex = selected ? 0 : -1;
    document.getElementById(other.getAttribute("aria-controls")).hidden = !selected;
  }
  if (focus) tab.focus();
  onShow[tab.id]?.();
}

/**
 * Wire up keyboard and click handling.
 * @param {Record<string, () => void>} handlers functions to run when a tab (by id) is shown
 */
export function initTabs(handlers) {
  onShow = handlers;
  const all = tabs();
  all.forEach((tab, index) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (step) selectTab(all[(index + step + all.length) % all.length]);
      if (event.key === "Home") selectTab(all[0]);
      if (event.key === "End") selectTab(all[all.length - 1]);
    });
  });
}
