/* Shared JSON client for the REST API. */

import { t } from "./i18n.js";
import { wipeAll } from "./wipe.js";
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

/** The query parameters of a link that name a place of the application, each with the pattern its whole value must match: the only ones
 * `next` keeps (ADR-194). The server has the same list (`NEXT_QUERY` in security.py); a test compares the two. */
export const NEXT_QUERY = {
  artifact: "[0-9]{1,9}",
  tab: "[a-z][a-z-]{0,31}",
  workbench: "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
};

/** The `next` for the page at `pathname` with the query `search`: the path and, of the query, the listed parameters whose first value matches. */
export function signInTarget(pathname, search) {
  const given = new URLSearchParams(search);
  const kept = new URLSearchParams();
  for (const [name, pattern] of Object.entries(NEXT_QUERY)) {
    const value = given.get(name);
    if (value !== null && new RegExp(`^(?:${pattern})$`).test(value)) kept.set(name, value);
  }
  const query = kept.toString();
  return query ? `${pathname}?${query}` : pathname;
}

/** The sign-in has expired (or was ended in another tab): wipe what this tab keeps of the person, go and sign in again, then come back
 * here. The path travels and, of the query, only what names a place (`signInTarget`): the rest can hold what the page was asked for (a
 * filter, a search) and must not reach the sign-in address or the history (ADR-194). */
function signIn() {
  if (!signingIn && window.location.pathname !== "/login") {
    signingIn = true;
    wipeAll("401", `/login?next=${encodeURIComponent(signInTarget(window.location.pathname, window.location.search))}`);
  }
  return new ApiError(t("http.your_sign_has_expired_please"), 401);
}

/** The small answers the server wrote into the first HTML (`<script type="application/json" data-first-get="/api/...">`, web/first_data.py): the
 * answer of the route, made by the same code. The first identical GET of this document (same URL, nothing in its options) is answered from the block
 * and the node is removed; every later GET, and every GET with a body, a method or a hook on the response, goes to the network. Collected once, when
 * this module is evaluated (the nodes are in the document before any module runs). An unreadable block is dropped and the request goes out. */
let documentData = null;
/** The URLs answered from the document so far, each with its answer as text: what a stream that opens later asks again, because the HTML is older
 * than the stream (`unlessUnchanged` then leaves a page that is already right alone). */
export const answeredFromDocument = new Map();

/** The text of a value with the keys of every object in order: the document writes its keys sorted (`tojson`), the API in the order of its model. */
function canonical(value) {
  return JSON.stringify(value, (_key, inner) =>
    inner && typeof inner === "object" && !Array.isArray(inner) ? Object.fromEntries(Object.keys(inner).sort().map((key) => [key, inner[key]])) : inner,
  );
}

/** The blocks the server wrote: the scripts inside its own container `#first-data` (templates/components/first_data.html), by URL. A script that
 * a page or an injected text adds anywhere else, or later, is not one of them: nothing it says is taken for an answer of the server. */
export function collectDocumentData(doc) {
  const blocks = new Map();
  const container = typeof doc?.querySelector === "function" ? doc.querySelector("#first-data") : null;
  if (container && typeof container.querySelectorAll === "function") {
    for (const node of container.querySelectorAll("script[data-first-get]")) blocks.set(node.getAttribute("data-first-get"), node);
  }
  return blocks;
}

// Collected once, when this module is evaluated: before any script of a page has run its first request, so none that it adds can be in it.
documentData = collectDocumentData(typeof document === "undefined" ? null : document);

function takeDocumentData(url) {
  documentData ??= collectDocumentData(typeof document === "undefined" ? null : document); // after a reset (tests)
  const node = documentData.get(url);
  if (!node) return undefined;
  documentData.delete(url);
  node.remove();
  try {
    const value = JSON.parse(node.textContent);
    answeredFromDocument.set(url, canonical(value));
    return value;
  } catch {
    return undefined;
  }
}

/** The block of the first HTML for this GET, or `undefined`; for a caller that must not wait for the network at all (the board at its start). */
export function firstDataOf(url) {
  return takeDocumentData(url);
}

/** `show` for the answer of a later read of `url`, except when it says what the document said (once: the next one is a change like any other). */
export function unlessUnchanged(url, show) {
  return (answer) => {
    const first = answeredFromDocument.get(url);
    answeredFromDocument.delete(url);
    if (first !== undefined && canonical(answer) === first) return undefined;
    return show(answer);
  };
}

/** For tests: forget what was read from the document. */
export function resetDocumentData() {
  documentData = null;
  answeredFromDocument.clear();
}

/** The writes of this page (not GET): how many are in flight and when the last one ended (ms). The open editor reads it to tell its own
 * change from a foreign one (editor/draft-follow-model.js). */
export const writes = { pending: 0, last: 0 };

export async function request(url, options = {}) {
  if (options.method === undefined && options.body === undefined && Object.keys(options).length === 0) {
    const first = takeDocumentData(url);
    if (first !== undefined) return first;
  }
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
