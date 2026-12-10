"use strict";

// All text goes through textContent: user content is never parsed as HTML.
const $ = (sel) => document.querySelector(sel);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function announce(message) {
  const status = $("#status");
  status.textContent = "";
  // Re-set after a tick so screen readers announce repeated messages.
  setTimeout(() => { status.textContent = message; }, 30);
}

async function api(path, { method = "GET", body, token, form } = {}) {
  const headers = {};
  if (token) headers["X-Manage-Token"] = token;
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method,
    headers,
    body: form || (body ? JSON.stringify(body) : undefined),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(
      Array.isArray(data.detail)
        ? data.detail.map((d) => `${d.field}: ${d.message}`).join("\n")
        : data.detail || `Request failed (${response.status})`
    );
    error.details = data.detail;
    throw error;
  }
  return data;
}

const formatDate = (iso) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

// ---------- saved cases (this device only) ----------
const STORE_KEY = "lfd.cases";
function loadCases() {
  try { return JSON.parse(localStorage.getItem(STORE_KEY)) || []; } catch { return []; }
}
function saveCase(entry) {
  try {
    const cases = loadCases().filter((c) => c.id !== entry.id);
    cases.unshift(entry);
    localStorage.setItem(STORE_KEY, JSON.stringify(cases.slice(0, 20)));
  } catch { /* storage unavailable: the token is still shown on screen */ }
}

// ---------- tabs ----------
const tabs = [...document.querySelectorAll('[role="tab"]')];
function selectTab(tab, focus = true) {
  for (const t of tabs) {
    const selected = t === tab;
    t.setAttribute("aria-selected", String(selected));
    t.tabIndex = selected ? 0 : -1;
    document.getElementById(t.getAttribute("aria-controls")).hidden = !selected;
  }
  if (focus) tab.focus();
  if (tab.id === "tab-browse") search();
  if (tab.id === "tab-cases") renderSavedCases();
}
tabs.forEach((tab, index) => {
  tab.addEventListener("click", () => selectTab(tab));
  tab.addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step) selectTab(tabs[(index + step + tabs.length) % tabs.length]);
    if (event.key === "Home") selectTab(tabs[0]);
    if (event.key === "End") selectTab(tabs[tabs.length - 1]);
  });
});

// ---------- report ----------
const reportForm = $("#report-form");
const hiddenField = $("#hidden-field");

function syncKind() {
  const found = reportForm.kind.value === "found";
  hiddenField.hidden = !found;
  $("#hidden_details").required = found;
}
reportForm.addEventListener("change", (e) => { if (e.target.name === "kind") syncKind(); });

// Hero buttons jump straight into the right kind of report.
for (const button of document.querySelectorAll("[data-start]")) {
  button.addEventListener("click", () => {
    selectTab($("#tab-report"), false);
    reportForm.querySelector(`input[name="kind"][value="${button.dataset.start}"]`).checked = true;
    syncKind();
    $("#app").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    $("#title").focus({ preventScroll: true });
  });
}

// Photo preview (local only, never uploaded until submit).
let previewUrl = null;
function setPreview(file) {
  const img = $("#image-preview");
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = file ? URL.createObjectURL(file) : null;
  img.hidden = !file;
  if (file) img.src = previewUrl; else img.removeAttribute("src");
  $("#dz-text").textContent = file ? `${file.name}. Click to change.` : "Choose a photo: JPEG, PNG or WebP, up to 5 MB";
}
$("#image").addEventListener("change", (e) => setPreview(e.target.files[0] || null));

// ---------- AI photo autofill ----------
let aiAvailable = false;
function syncAutofill() {
  $("#autofill").hidden = !(aiAvailable && $("#image").files.length);
}
$("#image").addEventListener("change", syncAutofill);

$("#autofill").addEventListener("click", async () => {
  const button = $("#autofill");
  const file = $("#image").files[0];
  if (!file) return;
  const form = new FormData();
  form.append("image", file);
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  button.lastChild.textContent = " Reading your photo…";
  announce("Gemini is reading your photo…");
  try {
    const data = await api("/api/autofill", { method: "POST", form });
    const filled = [["#title", data.title], ["#category", data.category], ["#description", data.description]];
    for (const [sel, value] of filled) {
      const field = $(sel);
      field.value = value;
      field.classList.remove("ai-filled");
      void field.offsetWidth; // restart the highlight animation
      field.classList.add("ai-filled");
    }
    announce("Filled in title, category and description from your photo. Please check them.");
    $("#title").focus();
  } catch (error) {
    announce(error.message);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
    button.lastChild.textContent = " Autofill from photo";
  }
});

function defaultWhen() {
  const now = new Date();
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
  $("#occurred_at").value = now.toISOString().slice(0, 16);
  $("#occurred_at").max = now.toISOString().slice(0, 16);
}

$("#use-location").addEventListener("click", () => {
  if (!navigator.geolocation) return announce("Location isn't available in this browser.");
  announce("Getting your location…");
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      $("#latitude").value = pos.coords.latitude.toFixed(5);
      $("#longitude").value = pos.coords.longitude.toFixed(5);
      announce("Location added. It improves matching and is never shown publicly.");
    },
    () => announce("Couldn't get your location. Type the place instead."),
    { timeout: 10000 }
  );
});

// Each error links to its field, so keyboard and screen-reader users can jump straight to it.
function showErrors(errors) {
  const box = $("#form-errors");
  const items = errors.map(({ id, text }) => {
    const field = id && document.getElementById(id);
    if (!field) return el("li", {}, text);
    field.setAttribute("aria-invalid", "true");
    return el("li", {}, el("a", { href: `#${id}`, onclick: (e) => { e.preventDefault(); field.focus(); } }, text));
  });
  const count = `${errors.length} problem${errors.length > 1 ? "s" : ""}`;
  box.replaceChildren(el("p", {}, `Please fix ${count}:`), el("ul", {}, items));
  box.hidden = false;
  box.focus();
}

reportForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  $("#form-errors").hidden = true;
  for (const input of reportForm.querySelectorAll("[aria-invalid]")) input.removeAttribute("aria-invalid");

  if (!reportForm.checkValidity()) {
    const invalid = [...reportForm.elements].filter((f) => f.willValidate && !f.validity.valid);
    showErrors(invalid.map((f) => ({ id: f.id, text: `${f.labels?.[0]?.textContent.trim() || f.name}: ${f.validationMessage}` })));
    return;
  }

  const form = new FormData(reportForm);
  form.set("occurred_at", new Date(form.get("occurred_at")).toISOString());
  if (!$("#image").files.length) form.delete("image");

  const button = $("#submit-report");
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  button.textContent = "Analysing and matching…";
  announce("Submitting your report. Our agents are analysing and searching for matches.");
  try {
    const data = await api("/api/items", { method: "POST", form });
    saveCase({ id: data.item.id, token: data.manage_token, title: data.item.title, kind: data.item.kind });
    renderReportResult(data);
    refreshStats();
    reportForm.reset();
    setPreview(null);
    syncAutofill();
    syncKind();
    defaultWhen();
  } catch (error) {
    showErrors(Array.isArray(error.details)
      ? error.details.map((d) => ({ id: d.field, text: `${d.field.replaceAll("_", " ")}: ${d.message}` }))
      : [{ text: error.message }]);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
    button.textContent = "Submit report";
  }
});

function renderReportResult(data) {
  const box = $("#report-result");
  const matches = data.matches
    ? `We found ${data.matches} possible match${data.matches > 1 ? "es" : ""}!`
    : "No match yet. We'll keep checking as new reports arrive.";
  box.replaceChildren(
    el("h3", {}, "Report saved"),
    el("p", {}, matches),
    el("p", {}, "Save these to manage your case from another device. The token is shown only once."),
    el("dl", { class: "secrets" },
      el("dt", {}, "Case ID"), el("dd", {}, el("code", {}, data.item.id)),
      el("dt", {}, "Manage token"), el("dd", {}, el("code", {}, data.manage_token))),
    el("button", { class: "btn btn-primary", type: "button", onclick: () => openCase(data.item.id, data.manage_token) }, "Open my case")
  );
  box.hidden = false;
  box.focus();
  announce("Report saved. " + matches);
}

// ---------- browse ----------
async function search(event) {
  event?.preventDefault();
  const params = new URLSearchParams();
  const q = $("#q").value.trim();
  const kind = $("#filter-kind").value;
  if (q) params.set("q", q);
  if (kind) params.set("kind", kind);
  const list = $("#results");
  try {
    const items = await api(`/api/items?${params}`);
    list.replaceChildren(
      ...(items.length
        ? items.map(itemCard)
        : [el("li", { class: "empty" }, "No open reports match that search.")])
    );
    announce(`${items.length} report${items.length === 1 ? "" : "s"} found.`);
  } catch (error) {
    announce(error.message);
  }
}
$("#search-form").addEventListener("submit", search);

function itemCard(item) {
  return el("li", { class: "card" },
    el("p", { class: `badge ${item.kind}` }, item.kind === "lost" ? "Lost" : "Found"),
    el("h3", {}, item.title),
    el("p", {}, item.description),
    el("p", { class: "meta" }, `${item.location_name} · ${formatDate(item.occurred_at)} · ${item.category.replace("_", " ")}`),
    item.attributes.length ? el("ul", { class: "tags", "aria-label": "Detected attributes" }, item.attributes.map((a) => el("li", {}, a))) : null
  );
}

// ---------- cases ----------
function renderSavedCases() {
  const cases = loadCases();
  $("#saved-cases").replaceChildren(
    ...(cases.length
      ? cases.map((c) => el("li", {},
          el("button", { type: "button", class: "case-link", onclick: () => openCase(c.id, c.token) },
            `${c.kind === "lost" ? "Lost" : "Found"}: ${c.title}`)))
      : [el("li", { class: "empty" }, "No cases on this device yet.")])
  );
}

$("#open-case-form").addEventListener("submit", (event) => {
  event.preventDefault();
  openCase($("#case-id").value.trim(), $("#case-token").value.trim());
});

let currentCase = null;

const AGENT_LABELS = {
  intake: "Intake agent",
  matching: "Matching agent",
  verification: "Verification agent",
  recovery: "Recovery agent",
  system: "System",
};

async function openCase(id, token) {
  selectTab($("#tab-cases"), false);
  currentCase = { id, token };
  const view = $("#case-view");
  view.replaceChildren(el("p", {}, "Loading case…"));
  try {
    const data = await api(`/api/cases/${encodeURIComponent(id)}`, { token });
    renderCase(data);
  } catch (error) {
    view.replaceChildren(el("p", { class: "errors", role: "alert" }, error.message));
  }
}

function renderCase({ item, matches, notifications }) {
  const view = $("#case-view");
  const heading = el("h3", { tabindex: "-1" }, `${item.kind === "lost" ? "Lost" : "Found"}: ${item.title}`);
  view.replaceChildren(
    el("article", { class: "card case", "aria-labelledby": "case-heading" },
      Object.assign(heading, { id: "case-heading" }),
      el("p", { class: "meta" }, `Status: ${item.status} · ${item.location_name} · ${formatDate(item.occurred_at)}`),
      item.ai_summary ? el("p", {}, el("strong", {}, "AI summary: "), item.ai_summary) : null,
      el("h4", {}, "Matches"),
      matches.length
        ? el("ol", { class: "matches" }, matches.map((m) => matchCard(m, item)))
        : el("p", {}, "No matches yet."),
      el("h4", {}, "Agent activity"),
      el("ol", { class: "timeline" }, notifications.map((n) => {
        const agent = AGENT_LABELS[n.agent] ? n.agent : "system";
        return el("li", { class: `tl-item tl-${agent}` },
          el("span", { class: "tl-agent" }, AGENT_LABELS[agent]),
          el("time", { datetime: n.created_at }, formatDate(n.created_at)),
          el("p", {}, n.message));
      }))
    )
  );
  heading.focus();
}

function matchCard(match, me) {
  const other = match.counterpart;
  const pct = Math.round(match.score * 100);
  const fill = el("span");
  fill.style.width = `${pct}%`; // CSSOM style is allowed by our CSP
  const body = el("li", { class: `match ${match.status}` },
    el("p", { class: "match-head" },
      el("strong", {}, other ? other.title : "Item"),
      el("span", { class: "score" }, `${pct}% match`),
      el("span", { class: `pill ${match.status}` }, match.status)),
    el("div", { class: "meter", role: "img", "aria-label": `Match confidence ${pct} percent` }, fill),
    other ? el("p", {}, other.description) : null,
    other ? el("p", { class: "meta" }, `${other.location_name} · ${formatDate(other.occurred_at)}`) : null,
    match.reasons.length ? el("p", { class: "meta" }, "Why: " + match.reasons.join("; ")) : null,
    match.feedback ? el("p", { class: "feedback" }, match.feedback) : null
  );

  if (me.kind === "lost" && match.status === "proposed") {
    body.append(el("button", { class: "btn btn-primary", type: "button", onclick: () => startVerification(match.id) }, "This is mine: verify"));
  }
  if (me.kind === "lost" && match.status === "verifying") {
    body.append(answersForm(match));
  }
  if (me.kind === "found" && match.status === "verified") {
    body.append(pickupForm(match));
  }
  return body;
}

async function startVerification(matchId) {
  try {
    announce("Preparing ownership questions…");
    await api(`/api/cases/${currentCase.id}/matches/${matchId}/verify`, { method: "POST", token: currentCase.token });
    await openCase(currentCase.id, currentCase.token);
    announce("Answer the questions to prove the item is yours.");
  } catch (error) {
    announce(error.message);
  }
}

function answersForm(match) {
  const form = el("form", { class: "answers" },
    el("p", {}, "Answer from memory. The finder recorded details only the owner would know."),
    match.questions.map((q, i) =>
      el("div", { class: "field" },
        el("label", { for: `a-${match.id}-${i}` }, q),
        el("input", { id: `a-${match.id}-${i}`, name: "answer", maxlength: "300", required: true, autocomplete: "off" }))),
    el("button", { class: "btn btn-primary", type: "submit" }, "Submit answers"));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const answers = [...form.querySelectorAll("input")].map((i) => i.value.trim());
    try {
      const data = await api(`/api/cases/${currentCase.id}/matches/${match.id}/answers`, {
        method: "POST", token: currentCase.token, body: { answers },
      });
      await openCase(currentCase.id, currentCase.token);
      if (data.pickup_code) showPickupCode(data.pickup_code);
      else announce(data.feedback);
    } catch (error) {
      announce(error.message);
    }
  });
  return form;
}

function showPickupCode(code) {
  const box = el("div", { class: "card success", role: "alert", tabindex: "-1" },
    el("h4", {}, "Ownership verified"),
    el("p", {}, "Your pickup code (shown once, write it down):"),
    el("p", { class: "code" }, code),
    el("p", {}, "Contact the finder using the email in your notifications and show them this code."));
  $("#case-view").prepend(box);
  box.focus();
}

function pickupForm(match) {
  const id = `pickup-${match.id}`;
  const form = el("form", { class: "answers" },
    el("div", { class: "field" },
      el("label", { for: id }, "Owner's pickup code"),
      el("input", { id, required: true, maxlength: "12", autocomplete: "off", pattern: "[A-Za-z0-9]{6,12}" })),
    el("button", { class: "btn btn-primary", type: "submit" }, "Confirm handover"));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api(`/api/cases/${currentCase.id}/matches/${match.id}/pickup`, {
        method: "POST", token: currentCase.token, body: { pickup_code: form.querySelector("input").value.trim().toUpperCase() },
      });
      await openCase(currentCase.id, currentCase.token);
      announce("Handover confirmed. Case closed.");
      refreshStats();
    } catch (error) {
      announce(error.message);
    }
  });
  return form;
}

// ---------- live case board ----------
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const shownStats = {};

function countTo(node, from, to) {
  if (reduceMotion || from === to) { node.textContent = String(to); return; }
  const start = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - start) / 700);
    node.textContent = String(Math.round(from + (to - from) * (1 - (1 - t) ** 3)));
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

async function refreshStats() {
  try {
    const stats = await api("/api/stats");
    for (const node of document.querySelectorAll("[data-stat]")) {
      const key = node.dataset.stat;
      const value = Number(stats[key]) || 0;
      const before = shownStats[key];
      countTo(node, before ?? 0, value);
      if (before !== undefined && before !== value) {
        const tile = node.closest(".tile");
        tile.classList.remove("bump");
        void tile.offsetWidth;
        tile.classList.add("bump");
      }
      shownStats[key] = value;
    }
    $("#board-updated").textContent = `Updated ${new Date().toLocaleTimeString(undefined, { timeStyle: "short" })}`;
  } catch { /* the board is a nice-to-have; ignore failures */ }
}

refreshStats();
setInterval(() => { if (!document.hidden) refreshStats(); }, 20000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshStats(); });

// ---------- start ----------
api("/api/info")
  .then((info) => {
    aiAvailable = info.ai === "gemini";
    $("#engine").textContent = aiAvailable ? "Powered by Gemini" : "Running in offline matching mode";
    syncAutofill();
  })
  .catch(() => {});
syncKind();
defaultWhen();
