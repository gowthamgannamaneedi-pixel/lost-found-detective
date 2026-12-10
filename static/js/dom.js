/**
 * Small DOM helpers. All text goes through textContent, so user content is
 * never parsed as HTML.
 * @module dom
 */

/** Delay before re-announcing, so screen readers repeat identical messages. */
const ANNOUNCE_DELAY_MS = 30;

/**
 * Find the first element matching a CSS selector. Every selector used by the app
 * names an element in index.html, so callers treat the result as present.
 * The result is typed loosely because selectors pick inputs, forms and buttons alike.
 * @param {string} selector
 * @returns {any}
 */
export const $ = (selector) => document.querySelector(selector);

/**
 * Create an element with attributes, event handlers and children.
 * Keys starting with "on" become event listeners; `class` sets className.
 * @param {string} tag
 * @param {Record<string, unknown>} [props]
 * @param {...(Node|string|number|null|false|Array)} children
 * @returns {HTMLElement}
 */
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) setProp(node, key, value);
  for (const child of children.flat()) appendChild(node, child);
  return node;
}

/**
 * Apply one `el()` property: a class name, an event handler or an attribute.
 * `false` and `null` leave the attribute out; `true` sets it with no value.
 * @param {HTMLElement} node
 * @param {string} key
 * @param {unknown} value
 */
function setProp(node, key, value) {
  if (key === "class") node.className = String(value);
  else if (key.startsWith("on")) node.addEventListener(key.slice(2), /** @type {EventListener} */ (value));
  else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : String(value));
}

/**
 * Append a child node, or a string as plain text. `null` and `false` are skipped.
 * @param {HTMLElement} node
 * @param {Node|string|number|null|false} child
 */
function appendChild(node, child) {
  if (child == null || child === false) return;
  node.append(child instanceof Node ? child : document.createTextNode(String(child)));
}

/**
 * Read a message to screen-reader users through the polite live region.
 * @param {string} message
 */
export function announce(message) {
  const status = $("#status");
  status.textContent = "";
  setTimeout(() => {
    status.textContent = message;
  }, ANNOUNCE_DELAY_MS);
}

/**
 * Format an ISO timestamp in the reader's locale, e.g. "Dec 10, 2026, 1:10 PM".
 * @param {string} iso
 * @returns {string}
 */
export const formatDate = (iso) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/**
 * Choose the singular or plural form of a word for a count.
 * @param {number} count
 * @param {string} one
 * @param {string} [many]
 * @returns {string}
 */
export const plural = (count, one, many = `${one}s`) => (count === 1 ? one : many);

/** @returns {boolean} true when the user asked the system to reduce motion. */
export const prefersReducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * Replay a CSS animation class on an element.
 * @param {HTMLElement} node
 * @param {string} className
 */
export function replayAnimation(node, className) {
  node.classList.remove(className);
  void node.offsetWidth; // force a reflow so the animation starts again
  node.classList.add(className);
}

/**
 * Show a busy state on a button while an async task runs, then restore it.
 * @template T
 * @param {HTMLButtonElement} button
 * @param {string} busyLabel
 * @param {() => Promise<T>} task
 * @returns {Promise<T>}
 */
export async function withBusyButton(button, busyLabel, task) {
  const label = button.lastChild;
  const original = label.textContent;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  label.textContent = busyLabel;
  try {
    return await task();
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
    label.textContent = original;
  }
}
