/* The card state (ADR-097) over the API: the values and the title of the field. Every call answers `{title, states}`. */
import { request } from "../http.js";

const path = (ref) => `/api/board/states/${encodeURIComponent(ref)}`;
const send = (url, method, body) => request(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export const listStates = () => request("/api/board/states");
/** Add a value ({name, tone?}). */
export const addState = (name, tone) => send("/api/board/states", "POST", { name, ...(tone ? { tone } : {}) });
/** Change a value: {name?, tone?, default?: true, show_on_card?: boolean}. */
export const updateState = (id, changes) => send(path(id), "PUT", changes);
export const deleteState = (id) => send(path(id), "DELETE");
/** Put the values in this order (ids, every value once). */
export const orderStates = (ids) => send("/api/board/states/order", "POST", { states: ids });
/** Rename the field. */
export const renameStateField = (title) => send("/api/board/states/title", "PUT", { title });
