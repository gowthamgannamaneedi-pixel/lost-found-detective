/**
 * Search open reports.
 * @module browse
 */

import { api } from "./api.js";
import { $, announce, el, formatDate, plural } from "./dom.js";

/**
 * A public report as a list card.
 * @param {object} item a PublicItem from the API
 * @returns {HTMLElement}
 */
export function itemCard(item) {
  const tags = item.attributes.length
    ? el("ul", { class: "tags", "aria-label": "Detected attributes" }, item.attributes.map((a) => el("li", {}, a)))
    : null;
  return el(
    "li",
    { class: "card" },
    el("p", { class: `badge ${item.kind}` }, item.kind === "lost" ? "Lost" : "Found"),
    el("h3", {}, item.title),
    el("p", {}, item.description),
    el("p", { class: "meta" }, `${item.location_name} · ${formatDate(item.occurred_at)} · ${item.category.replace("_", " ")}`),
    tags,
  );
}

/**
 * Run the search form's query and show the results.
 * @param {Event} [event]
 */
export async function search(event) {
  event?.preventDefault();
  const params = new URLSearchParams();
  const q = $("#q").value.trim();
  const kind = $("#filter-kind").value;
  if (q) params.set("q", q);
  if (kind) params.set("kind", kind);
  try {
    const items = await api(`/api/items?${params}`);
    const cards = items.length ? items.map(itemCard) : [el("li", { class: "empty" }, "No open reports match that search.")];
    $("#results").replaceChildren(...cards);
    announce(`${items.length} ${plural(items.length, "report")} found.`);
  } catch (error) {
    announce(error.message);
  }
}

/** Wire up the search form. */
export function initBrowse() {
  $("#search-form").addEventListener("submit", search);
}
