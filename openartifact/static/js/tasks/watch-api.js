/* Thin client for watching a card: /api/tasks/{ref}/watch (ADR-149). */

import { request } from "../http.js";

const url = (ref) => `/api/tasks/${encodeURIComponent(ref)}/watch`;

/** `{watching, types, available, default}` of the card for the acting person. */
export const getWatch = (ref) => request(url(ref));

/** Watch the card for `types`; answers what the server holds now. */
export const putWatch = (ref, types) => request(url(ref), { method: "PUT", body: JSON.stringify({ types }) });

/** Stop watching the card. */
export const deleteWatch = (ref) => request(url(ref), { method: "DELETE" });
