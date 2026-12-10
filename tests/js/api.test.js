import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";

import { api, ApiError, casePath } from "../../static/js/api.js";

/** Replace fetch with a stub that records the call and returns a canned response. */
function stubFetch(status, data) {
  const calls = [];
  globalThis.fetch = async (path, init) => {
    calls.push({ path, init });
    return {
      ok: status >= 200 && status < 300,
      status,
      json: async () => {
        if (data === undefined) throw new SyntaxError("no body");
        return data;
      },
    };
  };
  return calls;
}

afterEach(() => {
  delete globalThis.fetch;
});

describe("api", () => {
  it("sends JSON bodies with a content type", async () => {
    const calls = stubFetch(200, { ok: true });
    const data = await api("/api/items", { method: "POST", body: { title: "Wallet" } });
    assert.deepEqual(data, { ok: true });
    assert.equal(calls[0].init.method, "POST");
    assert.equal(calls[0].init.headers["Content-Type"], "application/json");
    assert.equal(calls[0].init.body, JSON.stringify({ title: "Wallet" }));
  });

  it("sends the manage token in a header, never in the URL", async () => {
    const calls = stubFetch(200, {});
    await api("/api/cases/abc", { token: "secret-token" });
    assert.equal(calls[0].init.headers["X-Manage-Token"], "secret-token");
    assert.ok(!calls[0].path.includes("secret-token"));
  });

  it("defaults to GET with no body or content type", async () => {
    const calls = stubFetch(200, []);
    await api("/api/items");
    assert.equal(calls[0].init.method, "GET");
    assert.equal(calls[0].init.body, undefined);
    assert.deepEqual(calls[0].init.headers, {});
  });

  it("passes multipart form data through untouched", async () => {
    const calls = stubFetch(200, {});
    const form = new FormData();
    form.append("title", "Keys");
    await api("/api/items", { method: "POST", form });
    assert.equal(calls[0].init.body, form);
    assert.equal(calls[0].init.headers["Content-Type"], undefined);
  });

  it("turns validation errors into per-field details", async () => {
    stubFetch(422, { detail: [{ field: "title", message: "too short" }] });
    const error = await api("/api/items").catch((e) => e);
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 422);
    assert.equal(error.message, "title: too short");
    assert.deepEqual(error.details, [{ field: "title", message: "too short" }]);
  });

  it("uses the server's message for other errors", async () => {
    stubFetch(429, { detail: "Too many wrong answers." });
    const error = await api("/api/cases/x").catch((e) => e);
    assert.equal(error.message, "Too many wrong answers.");
    assert.equal(error.details, undefined);
  });

  it("falls back to a generic message when the body is not JSON", async () => {
    stubFetch(502, undefined);
    const error = await api("/api/items").catch((e) => e);
    assert.equal(error.message, "Request failed (502)");
  });
});

describe("casePath", () => {
  it("joins the case id and sub-resources", () => {
    assert.equal(casePath("abc", "matches", "m1", "verify"), "/api/cases/abc/matches/m1/verify");
  });

  it("encodes every part so ids cannot change the path", () => {
    assert.equal(casePath("../admin", "a b"), "/api/cases/..%2Fadmin/a%20b");
  });
});
