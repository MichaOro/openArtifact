/* Client for the /api/pipelines and /api/actions endpoints; `kind` ("pipeline" | "action") picks the resource. */
import { request } from "../http.js";

const root = (kind) => (kind === "action" ? "/api/actions" : "/api/pipelines");
const base = (kind, id) => `${root(kind)}/${encodeURIComponent(id)}`;
const send = (method, url, body) => request(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });

/** `purpose` ("pipeline" | "guard", actions only, ADR-067) narrows the list to the actions for pipelines or for guards. */
/** `query` (optional URLSearchParams): the filter and the order of the list (`q`, `tag`, `status`, `sort`; ADR-176 2.6). */
export const listGraphs = (kind, purpose = null, query = null) => {
  const params = new URLSearchParams(query ?? "");
  if (purpose) params.set("purpose", purpose);
  const text = params.toString();
  return request(text ? `${root(kind)}?${text}` : root(kind));
};
/** `extra`: the description and tags the new definition starts with. */
export const createGraph = (kind, name, purpose = null, extra = {}) => send("POST", root(kind), { name, ...(purpose ? { purpose } : {}), ...extra });
export const usesOf = (kind, id) => request(`${base(kind, id)}/uses`);
export const stagesOf = (id) => request(`${base("pipeline", id)}/stages`);
export const renameGraph = (kind, id, name) => send("PATCH", base(kind, id), { name });
/** Change the name and/or, for an action, its purpose (a purpose in use on the other side is refused with the places named). */
export const updateGraph = (kind, id, fields) => send("PATCH", base(kind, id), fields);
export const deleteGraph = (kind, id) => send("DELETE", base(kind, id));

// versions (ADR-070): the list, one version with its frozen graph, publish the draft, publish an earlier version again
export const versionsOf = (kind, id) => request(`${base(kind, id)}/versions`);
export const versionOf = (kind, id, number) => request(`${base(kind, id)}/versions/${number}`);
/** `acknowledge`: publish although the check found something (the caller has seen the findings, ADR-082); without it the server refuses. */
export const publishGraph = (kind, id, acknowledge = false) => send("POST", `${base(kind, id)}/publish`, acknowledge ? { acknowledge: true } : undefined);
/** What publishing the draft would run into (ADR-082): `{findings: [{level, code, node_id, node_name, message, blocking, reference}], errors, warnings}`. */
export const checkGraph = (kind, id) => request(`${base(kind, id)}/check`);
/** The same question for the references alone (ADR-164): only the findings that are about a reference in a setting, each with its `reference`, without the code of the nodes being read. Light enough to ask after a change. */
export const checkReferences = (kind, id) => request(`${base(kind, id)}/check?scope=references`);
/** Throw the changes of the draft away: it is the published version again (answers the graph as it is now). */
export const discardGraphDraft = (kind, id) => send("POST", `${base(kind, id)}/draft/discard`);
export const republishGraph = (kind, id, number) => send("POST", `${base(kind, id)}/versions/${number}/republish`);

/** The graph the page asked for before its editor was built (`prefetchGraph`): read by the first `loadGraph` of the same graph, once. */
let early = null;
/** Ask for the graph now; the first `loadGraph` of it answers with this request instead of a second one. */
export function prefetchGraph(kind, id) {
  const answer = request(base(kind, id));
  answer.catch(() => {}); // the load that reads it shows a failure
  early = { kind, id, answer };
  return answer;
}
export function loadGraph(kind, id) {
  if (early?.kind === kind && early.id === id) {
    const { answer } = early;
    early = null; // every later load asks the server again
    return answer;
  }
  return request(base(kind, id));
}
/** The inputs and outputs of the version of a graph that RUNS (published, else the draft of a never published one; ADR-083 add. 2). */
export const loadContract = (kind, id) => request(`${base(kind, id)}/contract`);
/** `loadContract` of every definition a graph places, in one request: `{definition id: contract}`; a definition that is gone is not in it. */
export const loadContracts = (kind, id) => request(`${base(kind, id)}/contracts`);
export const addNode = (kind, id, node) => send("POST", `${base(kind, id)}/nodes`, node);
export const updateNode = (kind, id, nodeId, fields) => send("PATCH", `${base(kind, id)}/nodes/${encodeURIComponent(nodeId)}`, fields);
export const deleteNode = (kind, id, nodeId) => send("DELETE", `${base(kind, id)}/nodes/${encodeURIComponent(nodeId)}`);
export const connect = (kind, id, edge) => send("POST", `${base(kind, id)}/edges`, edge);
export const restyleEdge = (kind, id, edgeId, style) => send("PATCH", `${base(kind, id)}/edges/${encodeURIComponent(edgeId)}`, { style });
export const disconnect = (kind, id, edgeId) => send("DELETE", `${base(kind, id)}/edges/${encodeURIComponent(edgeId)}`);
/** The newest stored result of a node of a real run, in the shape of a mock (ADR-087): `{found, outcome, output, reason, data}`. */
export const lastResult = (kind, id, nodeId) => request(`${base(kind, id)}/nodes/${encodeURIComponent(nodeId)}/last-result`);
