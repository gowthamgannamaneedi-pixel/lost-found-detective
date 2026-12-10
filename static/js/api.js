/**
 * The only module that talks to the server.
 * @module api
 */

/** An HTTP error with the server's message and, for validation errors, per-field details. */
export class ApiError extends Error {
  /**
   * @param {string} message
   * @param {number} status
   * @param {Array<{field: string, message: string}>|undefined} details
   */
  constructor(message, status, details) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
  }
}

/**
 * Call the JSON API.
 * @param {string} path
 * @param {object} [options]
 * @param {string} [options.method]
 * @param {object} [options.body] JSON body
 * @param {FormData} [options.form] multipart body
 * @param {string} [options.token] manage token, sent in a header (never in the URL)
 * @returns {Promise<any>}
 * @throws {ApiError}
 */
export async function api(path, { method = "GET", body, form, token } = {}) {
  const response = await fetch(path, { method, headers: headersFor(body, token), body: form ?? jsonBody(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw errorFrom(response.status, data);
  return data;
}

/**
 * @param {object|undefined} body
 * @param {string|undefined} token
 * @returns {Record<string, string>}
 */
function headersFor(body, token) {
  /** @type {Record<string, string>} */
  const headers = {};
  if (token) headers["X-Manage-Token"] = token;
  if (body) headers["Content-Type"] = "application/json";
  return headers;
}

/** @param {object|undefined} body @returns {string|undefined} */
const jsonBody = (body) => (body ? JSON.stringify(body) : undefined);

/**
 * Build an ApiError from an error response. Validation errors (422) carry per-field details.
 * @param {number} status
 * @param {{detail?: unknown}} data
 * @returns {ApiError}
 */
function errorFrom(status, data) {
  const details = Array.isArray(data.detail) ? data.detail : undefined;
  const message = details
    ? details.map((d) => `${d.field}: ${d.message}`).join("\n")
    : String(data.detail || `Request failed (${status})`);
  return new ApiError(message, status, details);
}

/**
 * Path of a case resource, with ids safely encoded.
 * @param {string} itemId
 * @param {...string} rest
 * @returns {string}
 */
export const casePath = (itemId, ...rest) =>
  ["/api/cases", itemId, ...rest].map((part, i) => (i === 0 ? part : encodeURIComponent(part))).join("/");
