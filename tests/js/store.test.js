import assert from "node:assert/strict";
import { beforeEach, describe, it } from "node:test";

import { loadCases, saveCase } from "../../static/js/store.js";

/** A minimal in-memory stand-in for window.localStorage. */
class MemoryStorage {
  #items = new Map();
  getItem(key) {
    return this.#items.has(key) ? this.#items.get(key) : null;
  }
  setItem(key, value) {
    this.#items.set(key, String(value));
  }
}

const entry = (id) => ({ id, token: `t-${id}`, title: `Item ${id}`, kind: "lost" });

beforeEach(() => {
  globalThis.localStorage = new MemoryStorage();
});

describe("store", () => {
  it("starts empty", () => {
    assert.deepEqual(loadCases(), []);
  });

  it("keeps the newest case first", () => {
    saveCase(entry("a"));
    saveCase(entry("b"));
    assert.deepEqual(loadCases().map((c) => c.id), ["b", "a"]);
  });

  it("does not duplicate a case saved twice", () => {
    saveCase(entry("a"));
    saveCase(entry("b"));
    saveCase(entry("a"));
    assert.deepEqual(loadCases().map((c) => c.id), ["a", "b"]);
  });

  it("keeps at most 20 cases", () => {
    for (let i = 0; i < 25; i += 1) saveCase(entry(String(i)));
    const ids = loadCases().map((c) => c.id);
    assert.equal(ids.length, 20);
    assert.equal(ids[0], "24");
  });

  it("recovers from corrupted storage", () => {
    localStorage.setItem("lfd.cases", "{not json");
    assert.deepEqual(loadCases(), []);
  });

  it("does not throw when storage is unavailable", () => {
    globalThis.localStorage = {
      getItem() {
        throw new Error("blocked");
      },
      setItem() {
        throw new Error("blocked");
      },
    };
    assert.doesNotThrow(() => saveCase(entry("a")));
    assert.deepEqual(loadCases(), []);
  });
});
