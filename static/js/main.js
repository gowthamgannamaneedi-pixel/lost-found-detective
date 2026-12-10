/**
 * Entry point: connects the page's parts and reports which AI engine is active.
 * @module main
 */

import { api } from "./api.js";
import { startBoard } from "./board.js";
import { initBrowse, search } from "./browse.js";
import { initCases, renderSavedCases } from "./case-view.js";
import { $ } from "./dom.js";
import { initReport, setAiAvailable } from "./report.js";
import { initTabs } from "./tabs.js";

initTabs({ "tab-browse": search, "tab-cases": renderSavedCases });
initReport();
initBrowse();
initCases();
startBoard();

api("/api/info")
  .then((info) => {
    const gemini = info.ai === "gemini";
    $("#engine").textContent = gemini ? "Powered by Gemini" : "Running in offline matching mode";
    setAiAvailable(gemini);
  })
  .catch(() => {
    // Leave the default label; the rest of the page works without it.
  });
