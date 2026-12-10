/**
 * A reporter's private case: matches, ownership verification, handover and agent activity.
 * Every request carries the case's manage token.
 * @module case-view
 */

import { api, casePath } from "./api.js";
import { refreshStats } from "./board.js";
import { $, announce, el, formatDate } from "./dom.js";
import { confidencePercent, nextAction } from "./rules.js";
import { loadCases } from "./store.js";
import { selectTab } from "./tabs.js";

const AGENT_LABELS = {
  intake: "Intake agent",
  matching: "Matching agent",
  verification: "Verification agent",
  recovery: "Recovery agent",
  system: "System",
};

/** @type {{id: string, token: string} | null} the case on screen */
let current = null;

/**
 * Call a case endpoint for the case on screen, then reload it.
 * @param {string[]} path parts after the case id
 * @param {object} [body]
 * @returns {Promise<any>} the endpoint's response
 */
async function act(path, body) {
  const data = await api(casePath(current.id, ...path), { method: "POST", token: current.token, body });
  await openCase(current.id, current.token);
  return data;
}

/**
 * Run a case action, announcing any error instead of throwing.
 * @param {() => Promise<void>} task
 */
async function safely(task) {
  try {
    await task();
  } catch (error) {
    announce(error.message);
  }
}

/** @param {object} match @returns {HTMLElement} the form */
function answersForm(match) {
  const fields = match.questions.map((question, i) => {
    const id = `a-${match.id}-${i}`;
    return el(
      "div",
      { class: "field" },
      el("label", { for: id }, question),
      el("input", { id, name: "answer", maxlength: "300", required: true, autocomplete: "off" }),
    );
  });
  const form = el(
    "form",
    { class: "answers" },
    el("p", {}, "Answer from memory. The finder recorded details only the owner would know."),
    fields,
    el("button", { class: "btn btn-primary", type: "submit" }, "Submit answers"),
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const answers = [...form.querySelectorAll("input")].map((input) => input.value.trim());
    safely(async () => {
      const data = await act(["matches", match.id, "answers"], { answers });
      if (data.pickup_code) showPickupCode(data.pickup_code);
      else announce(data.feedback);
    });
  });
  return form;
}

/** @param {object} match @returns {HTMLElement} the form */
function pickupForm(match) {
  const id = `pickup-${match.id}`;
  const form = el(
    "form",
    { class: "answers" },
    el(
      "div",
      { class: "field" },
      el("label", { for: id }, "Owner's pickup code"),
      el("input", { id, required: true, maxlength: "12", autocomplete: "off", pattern: "[A-Za-z0-9]{6,12}" }),
    ),
    el("button", { class: "btn btn-primary", type: "submit" }, "Confirm handover"),
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const code = form.querySelector("input").value.trim().toUpperCase();
    safely(async () => {
      await act(["matches", match.id, "pickup"], { pickup_code: code });
      announce("Handover confirmed. Case closed.");
      refreshStats();
    });
  });
  return form;
}

/**
 * Show the one-time pickup code to a verified owner.
 * @param {string} code
 */
function showPickupCode(code) {
  const box = el(
    "div",
    { class: "card success", role: "alert", tabindex: "-1" },
    el("h4", {}, "Ownership verified"),
    el("p", {}, "Your pickup code (shown once, write it down):"),
    el("p", { class: "code" }, code),
    el("p", {}, "Contact the finder using the email in your notifications and show them this code."),
  );
  $("#case-view").prepend(box);
  box.focus();
}

/**
 * The next step this side of the match can take, if any.
 * @param {object} match
 * @param {object} me the viewer's own item
 * @returns {HTMLElement|null}
 */
function nextStep(match, me) {
  const action = nextAction(me.kind, match.status);
  if (action === "claim") return claimButton(match);
  if (action === "answer") return answersForm(match);
  if (action === "handover") return pickupForm(match);
  return null;
}

/**
 * The owner's "This is mine" button, which asks the Verification agent for questions.
 * @param {object} match
 * @returns {HTMLElement}
 */
function claimButton(match) {
  const claim = () =>
    safely(async () => {
      announce("Preparing ownership questions…");
      await act(["matches", match.id, "verify"]);
      announce("Answer the questions to prove the item is yours.");
    });
  return el("button", { class: "btn btn-primary", type: "button", onclick: claim }, "This is mine: verify");
}

/**
 * A match card with its confidence meter, reasons and next step.
 * @param {object} match
 * @param {object} me
 * @returns {HTMLElement}
 */
function matchCard(match, me) {
  const other = match.counterpart;
  const pct = confidencePercent(match.score);
  const fill = el("span");
  fill.style.width = `${pct}%`; // CSSOM styles are allowed by the CSP; inline style attributes are not
  return el(
    "li",
    { class: `match ${match.status}` },
    el(
      "p",
      { class: "match-head" },
      el("strong", {}, other ? other.title : "Item"),
      el("span", { class: "score" }, `${pct}% match`),
      el("span", { class: `pill ${match.status}` }, match.status),
    ),
    el("div", { class: "meter", role: "img", "aria-label": `Match confidence ${pct} percent` }, fill),
    other ? el("p", {}, other.description) : null,
    other ? el("p", { class: "meta" }, `${other.location_name} · ${formatDate(other.occurred_at)}`) : null,
    match.reasons.length ? el("p", { class: "meta" }, `Why: ${match.reasons.join("; ")}`) : null,
    match.feedback ? el("p", { class: "feedback" }, match.feedback) : null,
    nextStep(match, me),
  );
}

/**
 * The agent-activity timeline, newest first.
 * @param {Array<{agent: string, message: string, created_at: string}>} notifications
 * @returns {HTMLElement}
 */
function timeline(notifications) {
  return el(
    "ol",
    { class: "timeline" },
    notifications.map((note) => {
      const agent = note.agent in AGENT_LABELS ? note.agent : "system";
      return el(
        "li",
        { class: `tl-item tl-${agent}` },
        el("span", { class: "tl-agent" }, AGENT_LABELS[agent]),
        el("time", { datetime: note.created_at }, formatDate(note.created_at)),
        el("p", {}, note.message),
      );
    }),
  );
}

/** @param {{item: object, matches: object[], notifications: object[]}} data */
function renderCase({ item, matches, notifications }) {
  const heading = el("h3", { id: "case-heading", tabindex: "-1" }, `${item.kind === "lost" ? "Lost" : "Found"}: ${item.title}`);
  $("#case-view").replaceChildren(
    el(
      "article",
      { class: "card case", "aria-labelledby": "case-heading" },
      heading,
      el("p", { class: "meta" }, `Status: ${item.status} · ${item.location_name} · ${formatDate(item.occurred_at)}`),
      item.ai_summary ? el("p", {}, el("strong", {}, "AI summary: "), item.ai_summary) : null,
      el("h4", {}, "Matches"),
      matches.length ? el("ol", { class: "matches" }, matches.map((m) => matchCard(m, item))) : el("p", {}, "No matches yet."),
      el("h4", {}, "Agent activity"),
      timeline(notifications),
    ),
  );
  heading.focus();
}

/**
 * Switch to "My cases" and load a case.
 * @param {string} id
 * @param {string} token
 */
export async function openCase(id, token) {
  selectTab($("#tab-cases"), { focus: false });
  current = { id, token };
  const view = $("#case-view");
  view.replaceChildren(el("p", {}, "Loading case…"));
  try {
    renderCase(await api(casePath(id), { token }));
  } catch (error) {
    view.replaceChildren(el("p", { class: "errors", role: "alert" }, error.message));
  }
}

/** List the cases saved on this device. */
export function renderSavedCases() {
  const cases = loadCases();
  const entries = cases.map((saved) =>
    el(
      "li",
      {},
      el(
        "button",
        { type: "button", class: "case-link", onclick: () => openCase(saved.id, saved.token) },
        `${saved.kind === "lost" ? "Lost" : "Found"}: ${saved.title}`,
      ),
    ),
  );
  $("#saved-cases").replaceChildren(...(entries.length ? entries : [el("li", { class: "empty" }, "No cases on this device yet.")]));
}

/** Wire up the "open a case by ID and token" form. */
export function initCases() {
  $("#open-case-form").addEventListener("submit", (event) => {
    event.preventDefault();
    openCase($("#case-id").value.trim(), $("#case-token").value.trim());
  });
}
