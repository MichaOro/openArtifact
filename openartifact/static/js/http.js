/* Shared JSON client for the REST API. */

import { t } from "./i18n.js";
import { signInUrl, wipeAll } from "./wipe.js";
export class ApiError extends Error {
  /**
   * @param {string} message user-presentable message
   * @param {number} status HTTP status, 0 for network failures
   * @param {Record<string, string>} fieldErrors messages by field name
   * @param {string|null} detail the server's own explanation, when it sent a text (a refused rule, a conflict)
   * @param {string|null} code the stable word the server gave a refusal (`stopped`), for what a program must tell apart
   * @param {Record<string, unknown>} body the whole JSON body of the refusal, for the data a refusal carries besides its text (the free
   *   name `suggestion` of a taken Workbench name)
   */
  constructor(message, status, fieldErrors = {}, detail = null, code = null, body = {}) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.detail = detail;
    this.code = code;
    this.body = body;
  }
}

let signingIn = false;

/** The sign-in has expired (or was ended in another tab): wipe what this tab keeps of the person, go and sign in again, then come back
 * here. Only the path travels: a query can hold what the page was asked for (a filter, a search) and must not reach the sign-in address or
 * the history (ADR-194). */
function signIn() {
  if (!signingIn && window.location.pathname !== "/login") {
    signingIn = true;
    wipeAll("401", signInUrl());
  }
  return new ApiError(t("http.your_sign_has_expired_please"), 401);
}

/** The writes of this page (not GET): how many are in flight and when the last one ended (ms). The open editor reads it to tell its own
 * change from a foreign one (editor/draft-follow-model.js). */
export const writes = { pending: 0, last: 0 };

export async function request(url, options = {}) {
  const writing = Boolean(options.method) && options.method !== "GET";
  if (writing) writes.pending += 1;
  try {
    return await send(url, options);
  } finally {
    if (writing) {
      writes.pending -= 1;
      writes.last = Date.now();
    }
  }
}

/** A list the server pages: `{items, total}`, the entries of the page and the number of all of them (the header `X-Total-Count`; the
 * length of the page when the server does not send it). */
export async function requestList(url, options = {}) {
  let total = null;
  const items = await send(url, options, (response) => {
    total = Number.parseInt(response.headers.get("X-Total-Count") ?? "", 10);
  });
  return { items, total: Number.isFinite(total) ? total : (items?.length ?? 0) };
}

/** `fetch` for a call that wants the response itself (a download, a post whose answer is not read): a 401 takes the same way out as the
 * calls of `request` (wipe, sign-in) and is thrown as an ApiError. Every other answer, an error status too, is returned as it is. */
export async function fetchChecked(url, options = {}) {
  const response = await fetch(url, options);
  if (response.status === 401) throw signIn();
  return response;
}

async function send(url, options, onResponse = null) {
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: { Accept: "application/json", "Content-Type": "application/json", ...options.headers },
    });
  } catch {
    throw new ApiError(t("http.could_not_reach_server_please"), 0);
  }

  if (response.status === 204) return null;
  if (response.ok) {
    onResponse?.(response);
    return response.json();
  }
  if (response.status === 401) throw signIn();

  let detail = null;
  let code = null;
  let data = {};
  try {
    const body = await response.json();
    detail = body.detail;
    code = typeof body.code === "string" ? body.code : null;
    if (body && typeof body === "object") data = body;
  } catch {
    /* non-JSON error body */
  }

  if (response.status === 422 && Array.isArray(detail)) {
    const fieldErrors = {};
    for (const item of detail) {
      const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : null;
      if (typeof field === "string" && !(field in fieldErrors)) fieldErrors[field] = item.msg;
    }
    throw new ApiError(t("http.please_check_your_input"), 422, fieldErrors);
  }
  const text = typeof detail === "string" && detail ? detail : null;
  if (response.status >= 500) throw new ApiError(t("http.something_went_wrong_server_please"), response.status, {}, text);
  throw new ApiError(text ?? t("http.request_was_not_accepted"), response.status, {}, text, code, data);
}
