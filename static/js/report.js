/**
 * The report form: kind toggle, photo preview, Gemini photo autofill, location and submission.
 * @module report
 */

import { api } from "./api.js";
import { refreshStats } from "./board.js";
import { openCase } from "./case-view.js";
import { $, announce, el, plural, prefersReducedMotion, replayAnimation, withBusyButton } from "./dom.js";
import { toLocalInputValue } from "./rules.js";
import { saveCase } from "./store.js";
import { selectTab } from "./tabs.js";

const LOCATION_TIMEOUT_MS = 10_000;
const COORDINATE_DECIMALS = 5;
const DEFAULT_PHOTO_HINT = "Choose a photo: JPEG, PNG or WebP, up to 5 MB";

const form = () => $("#report-form");
const photoInput = () => $("#image");

let aiAvailable = false;
/** @type {string|null} object URL of the local photo preview */
let previewUrl = null;

/** Show the secret-detail field only for found items, where it is required. */
function syncKind() {
  const found = form().kind.value === "found";
  $("#hidden-field").hidden = !found;
  $("#hidden_details").required = found;
}

/** Show the autofill button only when Gemini is available and a photo is chosen. */
function syncAutofill() {
  $("#autofill").hidden = !(aiAvailable && photoInput().files.length);
}

/**
 * Preview a chosen photo locally. Nothing is uploaded until the report is submitted.
 * @param {File|null} file
 */
function setPreview(file) {
  const img = $("#image-preview");
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = file ? URL.createObjectURL(file) : null;
  img.hidden = !file;
  if (previewUrl) img.src = previewUrl;
  else img.removeAttribute("src");
  $("#dz-text").textContent = file ? `${file.name}. Click to change.` : DEFAULT_PHOTO_HINT;
}

/** Default "when" to now, which is also the latest allowed time. */
function defaultWhen() {
  const local = toLocalInputValue(new Date());
  $("#occurred_at").value = local;
  $("#occurred_at").max = local;
}

/** Ask Gemini to fill in title, category and description from the chosen photo. */
async function autofill() {
  const file = photoInput().files[0];
  if (!file) return;
  const body = new FormData();
  body.append("image", file);
  announce("Gemini is reading your photo…");
  await withBusyButton($("#autofill"), " Reading your photo…", async () => {
    try {
      const data = await api("/api/autofill", { method: "POST", form: body });
      for (const [id, value] of Object.entries({ title: data.title, category: data.category, description: data.description })) {
        const field = /** @type {HTMLInputElement} */ (document.getElementById(id));
        field.value = value;
        replayAnimation(field, "ai-filled");
      }
      announce("Filled in title, category and description from your photo. Please check them.");
      $("#title").focus();
    } catch (error) {
      announce(error.message);
    }
  });
}

/** Add the device's coordinates, which improve matching and are never shown publicly. */
function useLocation() {
  if (!navigator.geolocation) {
    announce("Location isn't available in this browser.");
    return;
  }
  announce("Getting your location…");
  navigator.geolocation.getCurrentPosition(
    (position) => {
      $("#latitude").value = position.coords.latitude.toFixed(COORDINATE_DECIMALS);
      $("#longitude").value = position.coords.longitude.toFixed(COORDINATE_DECIMALS);
      announce("Location added. It improves matching and is never shown publicly.");
    },
    () => announce("Couldn't get your location. Type the place instead."),
    { timeout: LOCATION_TIMEOUT_MS },
  );
}

/**
 * Show an error summary in which each error links to its field.
 * @param {Array<{id?: string, text: string}>} errors
 */
function showErrors(errors) {
  const items = errors.map(({ id, text }) => {
    const field = id && document.getElementById(id);
    if (!field) return el("li", {}, text);
    field.setAttribute("aria-invalid", "true");
    const jump = (event) => {
      event.preventDefault();
      field.focus();
    };
    return el("li", {}, el("a", { href: `#${id}`, onclick: jump }, text));
  });
  const box = $("#form-errors");
  box.replaceChildren(el("p", {}, `Please fix ${errors.length} ${plural(errors.length, "problem")}:`), el("ul", {}, items));
  box.hidden = false;
  box.focus();
}

/** Clear the error summary and every field's invalid state. */
function clearErrors() {
  $("#form-errors").hidden = true;
  for (const input of form().querySelectorAll("[aria-invalid]")) input.removeAttribute("aria-invalid");
}

/**
 * Show the saved report, its case ID and its one-time manage token.
 * @param {{item: object, manage_token: string, matches: number}} data
 */
function renderResult(data) {
  const summary = data.matches
    ? `We found ${data.matches} possible ${plural(data.matches, "match", "matches")}!`
    : "No match yet. We'll keep checking as new reports arrive.";
  const box = $("#report-result");
  box.replaceChildren(
    el("h3", {}, "Report saved"),
    el("p", {}, summary),
    el("p", {}, "Save these to manage your case from another device. The token is shown only once."),
    el(
      "dl",
      { class: "secrets" },
      el("dt", {}, "Case ID"),
      el("dd", {}, el("code", {}, data.item.id)),
      el("dt", {}, "Manage token"),
      el("dd", {}, el("code", {}, data.manage_token)),
    ),
    el("button", { class: "btn btn-primary", type: "button", onclick: () => openCase(data.item.id, data.manage_token) }, "Open my case"),
  );
  box.hidden = false;
  box.focus();
  announce(`Report saved. ${summary}`);
}

/** Return the form to its starting state after a successful report. */
function resetForm() {
  form().reset();
  setPreview(null);
  syncAutofill();
  syncKind();
  defaultWhen();
}

/** @returns {FormData} the form's data, ready to send */
function reportData() {
  const data = new FormData(form());
  data.set("occurred_at", new Date(String(data.get("occurred_at"))).toISOString());
  if (!photoInput().files.length) data.delete("image");
  return data;
}

/** @param {SubmitEvent} event */
async function submit(event) {
  event.preventDefault();
  clearErrors();
  if (!form().checkValidity()) {
    const invalid = [...form().elements].filter((f) => f.willValidate && !f.validity.valid);
    showErrors(invalid.map((f) => ({ id: f.id, text: `${f.labels?.[0]?.textContent.trim() || f.name}: ${f.validationMessage}` })));
    return;
  }
  announce("Submitting your report. Our agents are analysing and searching for matches.");
  await withBusyButton($("#submit-report"), "Analysing and matching…", async () => {
    try {
      const data = await api("/api/items", { method: "POST", form: reportData() });
      saveCase({ id: data.item.id, token: data.manage_token, title: data.item.title, kind: data.item.kind });
      renderResult(data);
      refreshStats();
      resetForm();
    } catch (error) {
      const errors = error.details
        ? error.details.map((d) => ({ id: d.field, text: `${d.field.replaceAll("_", " ")}: ${d.message}` }))
        : [{ text: error.message }];
      showErrors(errors);
    }
  });
}

/**
 * Jump from a hero button straight into the right kind of report.
 * @param {"lost"|"found"} kind
 */
function startReport(kind) {
  selectTab($("#tab-report"), { focus: false });
  form().querySelector(`input[name="kind"][value="${kind}"]`).checked = true;
  syncKind();
  $("#app").scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth" });
  $("#title").focus({ preventScroll: true });
}

/**
 * Record whether Gemini is available, which decides whether autofill is offered.
 * @param {boolean} available
 */
export function setAiAvailable(available) {
  aiAvailable = available;
  syncAutofill();
}

/** Wire up the report form and the hero buttons. */
export function initReport() {
  form().addEventListener("change", (event) => {
    if (event.target.name === "kind") syncKind();
  });
  form().addEventListener("submit", submit);
  photoInput().addEventListener("change", (event) => {
    setPreview(event.target.files[0] || null);
    syncAutofill();
  });
  $("#autofill").addEventListener("click", autofill);
  $("#use-location").addEventListener("click", useLocation);
  for (const button of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll("[data-start]"))) {
    button.addEventListener("click", () => startReport(button.dataset.start === "found" ? "found" : "lost"));
  }
  syncKind();
  defaultWhen();
}
