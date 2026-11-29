/* What the lane headers show (ADR-115) over the API: the board's default and the choices of every lane; a save replaces the whole set. */
import { request } from "../http.js";

export const listLaneHeader = () => request("/api/board/lane-header");
/** Replace the whole set: `{default: {count, sort, add, collapse}, lanes: [{lane, count?, sort?, add?, collapse?}]}` (see `saveBody` in lane-header-model.js). */
export const saveLaneHeader = (body) => request("/api/board/lane-header", { method: "PUT", body: JSON.stringify(body) });
