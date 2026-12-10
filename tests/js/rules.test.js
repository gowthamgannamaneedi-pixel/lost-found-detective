import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { formatDate, plural } from "../../static/js/dom.js";
import { confidencePercent, nextAction, toLocalInputValue } from "../../static/js/rules.js";

describe("nextAction", () => {
  it("lets only the owner claim and answer", () => {
    assert.equal(nextAction("lost", "proposed"), "claim");
    assert.equal(nextAction("lost", "verifying"), "answer");
    assert.equal(nextAction("found", "proposed"), null);
    assert.equal(nextAction("found", "verifying"), null);
  });

  it("lets only the finder confirm the handover", () => {
    assert.equal(nextAction("found", "verified"), "handover");
    assert.equal(nextAction("lost", "verified"), null);
  });

  it("offers nothing on closed matches", () => {
    for (const status of ["recovered", "rejected"]) {
      assert.equal(nextAction("lost", status), null);
      assert.equal(nextAction("found", status), null);
    }
  });
});

describe("toLocalInputValue", () => {
  it("produces a datetime-local value to the minute", () => {
    assert.match(toLocalInputValue(new Date()), /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
  });

  it("uses the local clock, not UTC", () => {
    const date = new Date(2026, 11, 10, 9, 5);
    assert.equal(toLocalInputValue(date), "2026-12-10T09:05");
  });
});

describe("confidencePercent", () => {
  it("rounds to a whole percentage", () => {
    assert.equal(confidencePercent(0.974), 97);
    assert.equal(confidencePercent(0.975), 98);
  });

  it("clamps out-of-range scores", () => {
    assert.equal(confidencePercent(1.2), 100);
    assert.equal(confidencePercent(-0.1), 0);
  });
});

describe("text helpers", () => {
  it("chooses singular or plural", () => {
    assert.equal(plural(1, "match"), "match");
    assert.equal(plural(2, "match", "matches"), "matches");
    assert.equal(plural(0, "attempt"), "attempts");
  });

  it("formats timestamps as readable dates", () => {
    assert.match(formatDate("2026-12-10T08:00:00Z"), /2026/);
  });
});
