/* The assistant's settings without the DOM (static/js/settings/assistant-model.js): the model list follows the provider, an inactive
 * provider is marked, the tools come in two groups, the bounds come from the server and the body of the save is the form's values. */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  editedSince,
  formValues,
  githubChoices,
  isDirty,
  modelAfterProvider,
  modelChoices,
  payloadOf,
  problemLines,
  providerChoices,
  refusalFields,
  toolChoices,
  withLimits,
} from "../../openartifact/static/js/settings/assistant-model.js";

const model = (name, extra = {}) => ({ name, label: name, enabled: true, available: true, default: false, ...extra });
const PROVIDERS = [
  { id: "p1", name: "Local", kind: "openai_compatible", active: true, default: true, secret_name: "K", models: [model("small", { default: true }), model("big"), model("off", { enabled: false })] },
  { id: "p2", name: "Cloud", kind: "openai_compatible", active: true, default: false, secret_name: null, models: [model("huge")] },
  { id: "p3", name: "Idle", kind: "openai_compatible", active: false, default: false, secret_name: null, models: [model("old", { enabled: false })] },
];

test("the provider choices start with the default, mark an inactive provider and keep a saved one that is gone", () => {
  const choices = providerChoices(PROVIDERS, "");
  assert.deepEqual(choices.map((c) => c.value), ["", "p1", "p2", "p3"]);
  assert.equal(choices[0].label, "Default provider (Local)");
  assert.equal(choices[3].label, "Idle (inactive)");
  assert.equal(choices[3].disabled, true); // nothing to choose from it
  assert.equal(providerChoices(PROVIDERS, "p3")[3].disabled, false); // but the saved one stays what it is
  const gone = providerChoices(PROVIDERS, "p9");
  assert.deepEqual(gone.at(-1), { value: "p9", label: "(deleted provider)" });
});

test("the models are those of the chosen provider, enabled ones only; an empty provider means the default provider", () => {
  assert.deepEqual(modelChoices(PROVIDERS, "p1", "").map((c) => c.value), ["", "small", "big"]);
  assert.deepEqual(modelChoices(PROVIDERS, "p2", "").map((c) => c.value), ["", "huge"]);
  assert.deepEqual(modelChoices(PROVIDERS, "", "").map((c) => c.value), ["", "small", "big"]);
  assert.equal(modelChoices(PROVIDERS, "", "")[0].label, "Default model (small)");
  assert.equal(modelChoices(PROVIDERS, "p2", "")[0].label, "Default model (none set)");
  assert.equal(modelChoices([], "", "")[0].label, "No provider");
});

test("a saved model that cannot be chosen is shown as not enabled, a model of another provider is dropped on a change", () => {
  assert.deepEqual(modelChoices(PROVIDERS, "p1", "off").at(-1), { value: "off", label: "off (not enabled)" });
  assert.equal(modelAfterProvider(PROVIDERS, "p1", "big"), "big");
  assert.equal(modelAfterProvider(PROVIDERS, "p2", "big"), "");
  assert.equal(modelAfterProvider(PROVIDERS, "p2", ""), "");
});

test("the tools are in two groups, Read first, each with its description as tooltip", () => {
  const tools = [
    { name: "move_card", kind: "write", description: "Moves a card." },
    { name: "list_cards", kind: "read", description: "Lists cards." },
    { name: "add_comment", kind: "write", description: "Adds a comment." },
    { name: "get_card", kind: "read", description: "Reads a card." },
  ];
  const choices = toolChoices(tools);
  assert.deepEqual(choices.map((c) => c.value), ["list_cards", "get_card", "move_card", "add_comment"]);
  assert.deepEqual(choices.map((c) => c.group), ["Read", "Read", "Write (only with Allow writes)", "Write (only with Allow writes)"]);
  assert.equal(choices[0].title, "Lists cards.");
});

test("a tool keeps its provider and its area for the tool picker; a provider without areas gets none", () => {
  const choices = toolChoices([
    { name: "get_card", kind: "read", provider: "openartifact", area: "cards", description: "Reads a card." },
    { name: "gh_read", kind: "read", provider: "other", area: null, description: "Reads." },
    { name: "old", kind: "read", description: "No provider and no area." },
  ]);
  assert.deepEqual(choices.map((c) => [c.provider, c.area]), [["openartifact", "cards"], ["other", null], ["openartifact", null]]);
});

test("the numbers take their bounds and defaults from the server, and the field with no choice is not drawn", () => {
  const manifest = {
    name: "assistant",
    sections: [
      { key: "limits", fields: [{ key: "max_iterations", min: 1, max: 500 }, { key: "max_parallel_sessions", min: 1, max: 1 }, { key: "allow_writes", widget: "switch" }] },
    ],
  };
  const limits = { max_iterations: { default: 100, minimum: 5, maximum: 50 }, max_parallel_sessions: { default: 1, minimum: 1, maximum: 1 } };
  const shown = withLimits(manifest, limits).sections[0].fields;
  assert.deepEqual(shown.map((f) => f.key), ["max_iterations", "allow_writes"]);
  assert.deepEqual([shown[0].min, shown[0].max, shown[0].default], [5, 50, 100]);
  assert.deepEqual(shown[1], { key: "allow_writes", widget: "switch" });
  assert.equal(manifest.sections[0].fields.length, 3); // the manifest itself is not changed
});

test("the body of the save is what the form holds: an empty provider and model are null, the hidden limit is left out", () => {
  const setting = { provider_id: null, model: null, enabled_tools: ["get_card"], allow_writes: false, max_iterations: 100, token_budget: null, total_timeout_seconds: 900, max_parallel_sessions: 1, available_tools: ["get_card"] };
  const values = formValues(setting);
  assert.deepEqual(values.provider_id, "");
  assert.deepEqual(payloadOf(values), {
    provider_id: null,
    model: null,
    enabled_tools: ["get_card"],
    allow_writes: false,
    github_credential: null,
    max_iterations: 100,
    token_budget: null,
    total_timeout_seconds: 900,
  });
  values.provider_id = "p1";
  values.model = "big";
  values.allow_writes = true;
  values.token_budget = 5000;
  assert.deepEqual(
    { ...payloadOf(values), enabled_tools: undefined },
    { provider_id: "p1", model: "big", enabled_tools: undefined, allow_writes: true, github_credential: null, max_iterations: 100, token_budget: 5000, total_timeout_seconds: 900 },
  );
  assert.equal(values.enabled_tools === payloadOf(values).enabled_tools, false); // a copy
});

test("there is something to save only when the form differs from what is stored", () => {
  const setting = { provider_id: "p1", model: "small", enabled_tools: [], allow_writes: false, max_iterations: 100, token_budget: null, total_timeout_seconds: 900 };
  const values = formValues(setting);
  assert.equal(isDirty(values, setting), false);
  values.enabled_tools = ["get_card"];
  assert.equal(isDirty(values, setting), true);
  values.enabled_tools = [];
  values.max_iterations = 7;
  assert.equal(isDirty(values, setting), true);
});

test("a refusal is placed at the field it starts with, or the provider, or stays general", () => {
  const values = { provider_id: "p1", model: "" };
  assert.deepEqual(refusalFields({ fieldErrors: { max_iterations: "Input should be a valid integer" } }, values), { fields: { max_iterations: "Input should be a valid integer" }, general: "" });
  assert.deepEqual(refusalFields({ detail: "Requests per session: use a number from 1 to 500" }, values), { fields: { max_iterations: "Requests per session: use a number from 1 to 500" }, general: "" });
  assert.deepEqual(refusalFields({ detail: "Time limit (seconds): use a number from 1 to 1800" }, values).fields, { total_timeout_seconds: "Time limit (seconds): use a number from 1 to 1800" });
  assert.deepEqual(Object.keys(refusalFields({ detail: "Provider: no such provider" }, values).fields), ["provider_id"]);
  assert.deepEqual(Object.keys(refusalFields({ detail: "Provider: model 'x' is not enabled" }, { provider_id: "p1", model: "x" }).fields), ["model"]);
  assert.deepEqual(refusalFields({ detail: "Operator only" }, values), { fields: {}, general: "Operator only" });
});

test("the problems of the saved choice are listed, none when it is usable", () => {
  assert.deepEqual(problemLines({ provider_id: "p1", model: "small", problems: [] }), []);
  assert.deepEqual(problemLines({ provider_id: null, model: null, problems: ["No provider is set up."] }), ["No provider is set up."]);
  assert.deepEqual(problemLines(undefined), []);
});

test("the GitHub token choice is none first, then the names; a saved name that is gone is marked; the body carries the name or null", () => {
  const choices = githubChoices(["GH_A", "GH_B"], "");
  assert.deepEqual(choices.map((c) => c.value), ["", "GH_A", "GH_B"]);
  assert.equal(choices[0].label, "No token (public data only)");
  const gone = githubChoices(["GH_A"], "GH_OLD");
  assert.deepEqual(gone.map((c) => c.value), ["", "GH_A", "GH_OLD"]);
  assert.equal(gone[2].label, "GH_OLD (not available)");
  const setting = { provider_id: null, model: null, enabled_tools: [], allow_writes: false, github_credential: "GH_A", max_iterations: 100, token_budget: null, total_timeout_seconds: 900 };
  const values = formValues(setting);
  assert.equal(values.github_credential, "GH_A");
  assert.equal(payloadOf(values).github_credential, "GH_A");
  assert.equal(isDirty(values, setting), false);
  values.github_credential = "";
  assert.equal(payloadOf(values).github_credential, null);
  assert.equal(isDirty(values, setting), true);
  assert.equal(formValues({ ...setting, github_credential: null }).github_credential, "");
});

test("a refusal of the GitHub token is placed at its field", () => {
  const refused = refusalFields({ detail: "GitHub token: there is no credential named 'X'" }, { provider_id: "", model: "" });
  assert.deepEqual(Object.keys(refused.fields), ["github_credential"]);
});

test("the keys edited while a save was on its way are the ones whose value is not the one that was sent", () => {
  const sent = payloadOf(formValues({ max_iterations: 100, total_timeout_seconds: 900, enabled_tools: ["a"] }));
  assert.deepEqual(editedSince(sent, formValues({ max_iterations: 100, total_timeout_seconds: 900, enabled_tools: ["a"] })), []);
  assert.deepEqual(editedSince(sent, formValues({ max_iterations: 100, total_timeout_seconds: 555, enabled_tools: ["a", "b"] })), ["enabled_tools", "total_timeout_seconds"]);
});
