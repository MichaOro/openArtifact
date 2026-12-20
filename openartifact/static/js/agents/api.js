/* Thin client for /api/agents and /api/providers (and the secret names a provider may refer to). */
import { request } from "../http.js";

const agent = (id) => `/api/agents/${encodeURIComponent(id)}`;
const provider = (id) => `/api/providers/${encodeURIComponent(id)}`;
const send = (method, url, body) => request(url, { method, ...(body === undefined ? {} : { body: JSON.stringify(body) }) });

/** `query` (optional URLSearchParams): the filter and the order of the list (`q`, `tag`, `status`, `sort`; ADR-176 2.6). */
export const listAgents = (query = null) => {
  const text = new URLSearchParams(query ?? "").toString();
  return request(text ? `/api/agents?${text}` : "/api/agents");
};
export const getAgent = (id) => request(agent(id));
export const createAgent = (data) => send("POST", "/api/agents", data);
export const updateAgent = (id, data) => send("PATCH", agent(id), data);
export const deleteAgent = (id) => send("DELETE", agent(id));
export const saveDraft = (id, config) => send("PUT", `${agent(id)}/draft`, config);
export const discardDraft = (id) => send("POST", `${agent(id)}/draft/discard`);
export const publishAgent = (id) => send("POST", `${agent(id)}/publish`);
export const getVersion = (id, number) => request(`${agent(id)}/versions/${number}`);
export const republishVersion = (id, number) => send("POST", `${agent(id)}/versions/${number}/republish`);
export const agentUses = (id) => request(`${agent(id)}/uses`);
/** The prompts as they would be sent; no request goes to a model. */
export const previewAgent = (id, body) => send("POST", `${agent(id)}/preview`, body);

/** The providers as rows: no model tables, only `model_count` and `enabled_model_count` (the models of one come from `getProvider`). */
export const listProviderSummary = () => request("/api/providers?view=summary");
export const getProvider = (id) => request(provider(id));
export const listProviders = () => request("/api/providers");
export const testProvider = (data) => send("POST", "/api/providers/test", data);
export const createProvider = (data) => send("POST", "/api/providers", data);
export const updateProvider = (id, data) => send("PATCH", provider(id), data);
export const deleteProvider = (id) => send("DELETE", provider(id));
export const checkProvider = (id) => send("POST", `${provider(id)}/test`);
export const refreshModels = (id) => send("POST", `${provider(id)}/models/refresh`);
export const addModel = (id, data) => send("POST", `${provider(id)}/models`, data);
export const updateModel = (id, modelId, data) => send("PATCH", `${provider(id)}/models/${encodeURIComponent(modelId)}`, data);
export const deleteModel = (id, modelId) => send("DELETE", `${provider(id)}/models/${encodeURIComponent(modelId)}`);

/** The external credentials (metadata only, never a value): the GitHub tokens an external agent clones and pushes with are among them. */
export const listCredentials = () => request("/api/credentials?category=external");
export const listSecrets = () => request("/api/secrets");
/** Stores or replaces a secret; the value is never read back. */
export const putSecret = (name, value) => send("PUT", `/api/secrets/${encodeURIComponent(name)}`, { value });

/** Take an agent out of one agent node: the node's agent_id is emptied (the existing graph API; ADR-047). */
export const removeAgentReference = (actionId, nodeId) =>
  request(`/api/actions/${encodeURIComponent(actionId)}/nodes/${encodeURIComponent(nodeId)}`, { method: "PATCH", body: JSON.stringify({ config: { agent_id: "" } }) });

/** The runtimes of an agent with their providers and model suggestions (the server's one registry, ADR-116 addendum 2). */
export const runtimeCatalog = () => request("/api/agents/runtime-catalog");
/** Installed, previous and pinned version of every external runtime; only the operator may ask. */
export const runtimeStatuses = () => request("/api/settings/runtimes");
export const installRuntime = (runtime) => send("POST", `/api/settings/runtimes/${encodeURIComponent(runtime)}/install`);
export const rollbackRuntime = (runtime) => send("POST", `/api/settings/runtimes/${encodeURIComponent(runtime)}/rollback`);
