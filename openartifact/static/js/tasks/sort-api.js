/* The sort rules of the board (ADR-107) over the API: the board's default and the rule of every lane; a save replaces the whole set. */
import { request } from "../http.js";

export const listSort = () => request("/api/board/sort");
/** Replace the whole set: `{default: {mode, criteria}, lanes: [{lane, mode, criteria}]}` (see `saveBody` in sort-model.js). */
export const saveSort = (body) => request("/api/board/sort", { method: "PUT", body: JSON.stringify(body) });
