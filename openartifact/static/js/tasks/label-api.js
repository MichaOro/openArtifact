/* The card labels (ADR-098) over the API: the labels the user defined. Every call answers `{labels}`. */
import { request } from "../http.js";

const path = (ref) => `/api/board/labels/${encodeURIComponent(ref)}`;
const send = (url, method, body) => request(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export const listLabels = () => request("/api/board/labels");
/** Add a label ({name, tone?}). */
export const addLabel = (name, tone) => send("/api/board/labels", "POST", { name, ...(tone ? { tone } : {}) });
/** Change a label: {name?, tone?}. */
export const updateLabel = (id, changes) => send(path(id), "PUT", changes);
/** Delete a label; `confirm` takes it off the cards that carry it (the server refuses without it while cards carry it). */
export const deleteLabel = (id, confirm = false) => send(`${path(id)}${confirm ? "?confirm=true" : ""}`, "DELETE");
/** Put the labels in this order (ids, every label once). */
export const orderLabels = (ids) => send("/api/board/labels/order", "POST", { labels: ids });
