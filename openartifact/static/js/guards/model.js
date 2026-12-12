/* The pure part of the guard library (ADR-060): what a guard says in one line, how often it is used, what the shield of a
 * scope says and which guards the "Add a guard" popup offers. No DOM, no requests: tests/js/guards-model.test.mjs. */
import * as rules from "../components/rule-model.js";
import { t, tn } from "../i18n.js";

export const SCOPES = ["pipeline", "stage", "action", "definition", "node"];
export const EVENTS = ["enter", "pass", "error", "leave", "fail"];

/** A scope that is the graph itself (a pipeline, or an action definition as a whole): it has no node id of its own. */
export const isGraphScope = (type) => type === "pipeline" || type === "definition";

const keyOf = (fieldKey) => fieldKey.replace(/\.$/, "").replace(/\./g, "_");

/** The server's guard schema (`GET /api/rules/schemas/guard`) as the rule builder takes it, with its labels from the
 * dictionary. `lanes` (`GET /api/lanes`) are what the field "Artifacts in lane" offers: by title, stored as the id. */
export function builderSchema(schema, lanes = []) {
  return {
    actions: schema.consequences.map((c) => ({ key: c.key, label: t(`guards.consequence.${c.key}`), phrase: "", effect: "" })),
    fields: schema.fields.map((f) => ({
      key: f.key,
      prefix: f.prefix ?? undefined,
      names: f.names ?? undefined,
      lanes: f.names === "lanes" ? lanes.map((lane) => ({ id: lane.id, title: lane.title })) : undefined,
      kind: f.kind,
      label: t(`guards.field.${keyOf(f.key)}`),
      minimum: f.minimum,
      units: f.units,
      default: f.kind === "duration" ? 600 : f.kind === "count" ? 5 : 0,
      options: f.options.map((o) => ({ value: o, label: t(`guards.last_status.${o}`) })),
      operators: f.operators.map((o) => ({ key: o, label: t(`guards.operator.${o}`) })),
    })),
  };
}

/** The values the system gives a guard's own action as `${var.NAME}` (the server's one list, `variables` of `GET /api/rules/schemas/guard`,
 * guards/variables.py, ADR-177), as the Mapping Explorer and the suggestions of a guard action list them: each with its name, its type, its text
 * (the label of the condition's field it comes from, in the language of the page) and, for one that is there only sometimes, when (`when`).
 * The family of the lanes is one value per lane of `lanes` (`GET /api/lanes`): `guard_lane_` and the lane's id with `-` as `_` (as the engine
 * names it), with the lane's title. */
export function guardValues(variables = [], lanes = []) {
  const out = [];
  for (const v of variables ?? []) {
    const label = v.field ? t(`guards.field.${keyOf(v.field)}`) : t(`guards.value.${v.name.replace(/^guard_/, "")}`);
    const text = v.unit === "seconds" ? t("guards.value.in_seconds", { text: label }) : label;
    const when = v.when && v.when !== "always" ? t(`guards.value_when.${v.when}`) : "";
    const type = v.type === "text" ? "text" : "number";
    if (v.family === "lanes") {
      for (const lane of lanes ?? []) out.push({ name: `${v.name}${String(lane.id).replace(/[-.]/g, "_")}`, type, text: t("guards.value.lane", { lane: lane.title }), when });
      continue;
    }
    out.push({ name: v.name, type, text, when });
  }
  return out;
}

/** Seconds in words with the largest whole unit ("15 minutes", "90 seconds"). */
export function seconds(value) {
  const { amount, unit } = rules.splitDuration(value, ["days", "hours", "minutes", "seconds"]);
  return tn(`components.rule_model.duration.${unit}`, amount);
}

/** What fires a guard, short: "On entered" / "Every 1 minute, held 5 minutes". */
export function triggerText(trigger) {
  if (!trigger || trigger.type !== "interval") {
    const events = (trigger?.events ?? []).map((e) => t(`guards.event_short.${e}`)).join(", ");
    return t("guards.summary.on_events", { events: events || "–" });
  }
  const parts = [t("guards.summary.every", { every: seconds(trigger.every_seconds ?? 0) })];
  if (trigger.for_seconds) parts.push(t("guards.summary.held", { held: seconds(trigger.for_seconds) }));
  return parts.join(", ");
}

/** The one line a guard is described by in the library and the popups: its trigger and its condition. */
export function summaryLine(guard, schema) {
  const condition = schema && guard.when ? rules.describe(guard.when, schema) : "";
  return `${triggerText(guard.trigger)} · ${condition || t("guards.summary.no_condition")}`;
}

/** "Used in 2 places" / "Not used yet". */
export function usedText(count) {
  return count ? tn("guards.used_in", count) : t("guards.unused");
}

/** The tooltip and accessible name of a scope's shield: "1 guard configured" (guards act only while a run goes, so it
 * never says "active"). */
export function shieldText(count) {
  return tn("guards.shield_tooltip", count);
}

/** Why a definition cannot be deleted, or "" when it can. */
export function deleteBlocked(guard) {
  return guard.used_by ? tn("guards.delete_blocked", guard.used_by) : "";
}

/** The attachments of one scope, with their definition: `{attachment, guard}`, by the guard's name. */
export function attachedTo(guards, type, id) {
  const found = [];
  for (const guard of guards) {
    for (const attachment of guard.attachments ?? []) {
      if (attachment.scope_type === type && attachment.scope_id === id) found.push({ attachment, guard });
    }
  }
  return found.sort((a, b) => a.guard.name.localeCompare(b.guard.name) || a.attachment.id.localeCompare(b.attachment.id));
}

/** How many attachments the scopes of one graph (a pipeline or an action definition) have, by `type|id`. */
export function countsByScope(guards, graphId) {
  const counts = new Map();
  for (const guard of guards) {
    for (const a of guard.attachments ?? []) {
      if ((a.graph_id ?? a.pipeline_id) !== graphId) continue;
      const key = `${a.scope_type}|${a.scope_id}`;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
  }
  return counts;
}

/** The guards that sit INSIDE an action definition (on the whole action or on one of its nodes), `{attachment, guard}`,
 * by the guard's name: what the pipeline's action card shows under "In the action". */
export function innerOf(guards, definitionId) {
  const found = [];
  if (!definitionId) return found;
  for (const guard of guards) {
    for (const attachment of guard.attachments ?? []) {
      if ((attachment.graph_id ?? attachment.pipeline_id) === definitionId) found.push({ attachment, guard });
    }
  }
  return found.sort((a, b) => a.guard.name.localeCompare(b.guard.name) || a.attachment.id.localeCompare(b.attachment.id));
}

/** What an inner guard watches, in words: "the whole action" or "node Summarise". */
export function innerScopeText(attachment) {
  return attachment.scope_type === "node" ? t("guards.inner_node", { name: attachment.scope_name || "?" }) : t("guards.inner_whole");
}

/** The name of the action the inner guards belong to (they all sit in the one definition the card runs). */
export function innerHolderName(inner) {
  return inner.find(({ attachment }) => attachment.holder_name)?.attachment.holder_name ?? "";
}

/** How many guards a card's shield counts: its own attachments and, for an action, the ones inside its definition. */
export function shieldCount(own, inner) {
  return own + inner;
}

/** The guards the "Add a guard" popup offers for a scope: allowed on that kind of scope, not attached to it yet and
 * matching the search (name or description, any case), by name. */
export function attachable(guards, type, id, query = "") {
  const wanted = query.trim().toLowerCase();
  return guards
    .filter((g) => (g.scope_types ?? SCOPES).includes(type))
    .filter((g) => !(g.attachments ?? []).some((a) => a.scope_type === type && a.scope_id === id))
    .filter((g) => !wanted || g.name.toLowerCase().includes(wanted) || (g.description ?? "").toLowerCase().includes(wanted))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** The library page's search: name, description or the summary line. */
export function matches(guard, query, schema) {
  const wanted = query.trim().toLowerCase();
  if (!wanted) return true;
  return [guard.name, guard.description ?? "", summaryLine(guard, schema)].some((text) => text.toLowerCase().includes(wanted));
}

/** A blank definition as the editor starts it. */
export function blank(name) {
  return {
    name,
    description: "",
    scope_types: [...SCOPES],
    trigger: { type: "event", events: ["enter"] },
    when: rules.emptyGroup(),
    consequence: "pause",
    fallback: "pause",
    escalation: [],
    fire: "every",
    action_id: null,
    tags: [],
  };
}

/** What the server takes from the editor: the trigger without the fields of the other kind, and the tags the guard carries (ADR-176: its
 * own, not part of the draft; the server keeps them apart). */
export function body(state) {
  const trigger =
    state.trigger.type === "event"
      ? { type: "event", events: state.trigger.events }
      : { type: "interval", every_seconds: state.trigger.every_seconds, for_seconds: state.trigger.for_seconds ?? 0, cooldown_seconds: state.trigger.cooldown_seconds ?? 0 };
  return {
    name: state.name.trim(),
    scope_types: SCOPES.filter((s) => state.scope_types.includes(s)),
    trigger,
    when: state.when,
    consequence: state.consequence,
    fallback: state.fallback ?? "pause",
    escalation: state.escalation,
    fire: state.fire ?? "every",
    action_id: state.action_id ?? null,
    // only a state that holds its tags sends them: one without the field (read from somewhere that has none) leaves them as they are
    ...(Array.isArray(state.tags) ? { tags: [...state.tags] } : {}),
  };
}

/** Why the editor cannot save yet, or "". */
export function problem(state, schema) {
  if (!state.name.trim()) return t("guards.name_needed");
  if (!state.scope_types.length) return t("guards.scopes_needed");
  if (!rules.isComplete(state.when, schema)) return t("guards.condition_incomplete");
  if (state.trigger.type === "event" && !state.trigger.events.length) return t("guards.event_needed");
  return "";
}

/** What a firing-rate step says: "From firing 2 on: every 3 rounds" / "From firing 3 on: every 5 minutes". */
export function escalationText(step) {
  return step.every_runs ? tn("guards.panel.step_runs", step.every_runs, { from: step.from_firing }) : t("guards.panel.step_seconds", { from: step.from_firing, every: seconds(step.every_seconds ?? 0) });
}

/** The sentence under a guard's preview: for how many of the running scopes its condition holds right now. One text for the
 * guard editor and the detail panel of the library. `result` is `{running_scopes, matching}` of `POST /api/guards/preview`. */
export function previewText(result) {
  return result.running_scopes ? tn("guards.preview_fires", result.matching, { running: result.running_scopes }) : t("guards.preview_none_running");
}

/** The words of the publication mark and of the Versions tab where they differ for a guard (ADR-081): a guard that was never published
 * watches nothing, and switching it on or off is not part of a version. `null`: the words of a pipeline or an action. */
export function versionWords(key, params) {
  switch (key) {
    case "note_nothing_published":
      return t("guard_versions.note_nothing_published");
    case "note_equal":
      return t("guard_versions.note_equal", params);
    case "note_changed":
      return t("guard_versions.note_changed", params);
    case "publish_confirm":
      return t("guard_versions.publish_confirm");
    case "popup_label":
      return t("guard_versions.popup_label");
    default:
      return null;
  }
}

/** What the guard window says after a publication that changed what the places of the guard map (ADR-177 §5.4): the `findings` of the publish
 * answer (`{level, code, where, message}`, warnings) as the options of the confirmation window shown as a notice (nothing to confirm, only
 * Close), each finding a line with its place in bold. `null` when the answer has none. */
export function publishedFindings(findings) {
  if (!Array.isArray(findings) || !findings.length) return null;
  return {
    title: t("guard_versions.published_findings_title"),
    message: t("guard_versions.published_findings_message", { count: findings.length }),
    items: findings.map((f) => ({ level: "warning", mark: t("graph_versions.finding_warning"), label: f.where, text: f.message })),
    tone: "primary",
    blocked: true,
  };
}

/** The calls of a guard's versions, in the shape the Versions tab and the publication mark take (`/api/guards/{id}/...`). */
export function versionCalls(send) {
  const base = (id) => `/api/guards/${encodeURIComponent(id)}`;
  return {
    versions: (id) => send(`${base(id)}/versions`, "GET"),
    version: (id, number) => send(`${base(id)}/versions/${number}`, "GET"),
    publish: (id) => send(`${base(id)}/publish`, "POST"),
    republish: (id, number) => send(`${base(id)}/versions/${number}/republish`, "POST"),
    discard: (id) => send(`${base(id)}/draft/discard`, "POST"),
  };
}

// ── the inputs of a guard's action, filled where the guard is attached (ADR-177 §5.7) ─────────────

/** The inputs the action of a guard declares where it is attached (`runs_action_id`, the version of the action that runs), from what the editor
 * has read of the contracts (`contracts.get(actionId)`: `{inputs}`); `[]` for a guard that runs no action, an action that declares none, or one
 * not read (yet). The editors show the mapping rows only when this is not empty. */
export function inputsOfGuard(guard, contracts) {
  const id = guard?.runs_action_id;
  if (!id) return [];
  const inputs = contracts?.get(id)?.inputs;
  return Array.isArray(inputs) ? inputs : [];
}

/** What a mapping field of a place may name (`data-reference-scope`, editor/mapping-model.js `fitsField`): on a node of an action the guard fires
 * while its action runs, so the action's inputs and loop are there ("all"); on every other scope they are not ("guard", ADR-177 §5.6). */
export const referenceScopeOf = (scopeType) => (scopeType === "node" ? "all" : "guard");

/** The names of the required inputs that a place leaves without a value and that have no default: what makes the guard's action fail when it
 * fires, so the shield's row and the node window mark the guard. A value of blanks is no value (the server keeps only filled rows). */
export function missingInputs(inputs, values = {}) {
  const given = values && typeof values === "object" ? values : {};
  return (inputs ?? [])
    .filter((spec) => spec.required && !String(spec.default ?? "").trim())
    .filter((spec) => !String(given[spec.name] ?? "").trim())
    .map((spec) => spec.name);
}

/** The words of the fallback a guard does when its action fails ("Pause the run"), as the guard window says them. */
function fallbackLabel(fallback) {
  if (fallback === "abort") return t("guards.consequence.abort");
  if (fallback === "continue") return t("guards.consequence.continue");
  return t("guards.consequence.pause");
}

/** What happens when the guard fires and a required input has no value: its action fails, so "If its action fails" decides. Said under the rows
 * of the attach dialog and the inputs dialog, so a place may be set up before the value exists. "now" is what the **published** version does
 * (`published_fallback`, ADR-177 §5.8): a run freezes that version, not the draft; a guard never published says so instead (it watches nothing). */
export function emptyRequiredText(guard) {
  const now = guard?.published_version == null ? t("guards.not_published_hint") : fallbackLabel(guard.published_fallback);
  return t("guards.inputs.empty_required", { fallback: now });
}

/** One line per input an action declares, as the guard window lists them under the chosen action (ADR-177 §5.8): its name, its type in words
 * (the words of the Trigger's type list) and what it needs, in the words of the mapping rows ("(required)", "Default: 5"; "" for an optional
 * input without a default). */
export function inputLines(inputs) {
  return (inputs ?? []).map((spec) => {
    const need = [spec.required ? t("editor.setting_controls.mapping_required") : "", String(spec.default ?? "").trim() ? `${t("editor.setting_controls.mapping_default")}: ${spec.default}` : ""];
    return { name: spec.name, type: t(`components.schema_fields.type.${spec.type ?? "text"}`), need: need.filter(Boolean).join(" · ") };
  });
}

/** The heading of that list: with the version of the action that runs ("Inputs of the action (v4 runs)"), or without one for an action never
 * published (its draft runs). */
export function inputsHeading(version) {
  return version ? t("guards.inputs.picker_heading_version", { version }) : t("guards.inputs.picker_heading");
}

/** Whether the guard window says that the places still map another action's inputs: the guard is published and its published version runs
 * another action than the one the draft chose (or none), so the places fill the chosen action's inputs only once the draft is published. */
export function inputsWaitForPublish(guard, chosenId) {
  return Boolean(chosenId) && guard?.published_version != null && (guard.runs_action_id ?? null) !== chosenId;
}

/** What one place gives the inputs of its guard's action, for the Usage tab of the Guards page (ADR-177 §5.8), in the words and with the mark of
 * the editors: `inputs` the action the guard runs declares ([] for none), `values` the place's `input_values`. `{needs, missing, unknown, text}`:
 * `missing` the required inputs without a value and without a default (`missingInputs`, what the shield's row marks), `unknown` the names the
 * place gives a value that the action does not take (all of them when the guard runs no action that takes inputs); `text` the line to show, ""
 * when there is nothing to say (the action takes no inputs and the place gives none). `mark`: whether the line carries the warning mark. */
export function placeInputs(inputs, values = {}) {
  const declared = new Set((inputs ?? []).map((spec) => spec.name));
  const given = values && typeof values === "object" ? values : {};
  const filled = Object.keys(given).filter((name) => String(given[name] ?? "").trim());
  const missing = missingInputs(inputs, given);
  const unknown = filled.filter((name) => !declared.has(name)).sort();
  const lines = [];
  if (missing.length) lines.push(t("guards.inputs.missing", { inputs: missing.join(", ") }));
  if (unknown.length) lines.push(t("guards.inputs.not_taken", { inputs: unknown.join(", ") }));
  if (!lines.length && declared.size) lines.push(t("guards.inputs.all_given"));
  return { needs: declared.size > 0, missing, unknown, mark: Boolean(missing.length || unknown.length), text: lines.join(" ") };
}

/** The calls of a guard's versions (`versionCalls`) that keep what the last publication answered about the places of the guard (`findings`,
 * ADR-177 §5.4) until it is taken: `takeFindings()` gives the notice of `publishedFindings` once (null when there is none). One way for the
 * guard window (its mark's Publish) and the Versions tab of the Guards page (Publish, Publish again). */
export function keepingFindings(calls) {
  let kept = null;
  const keep = (answer) => {
    kept = answer?.findings ?? [];
    return answer;
  };
  return {
    ...calls,
    publish: async (...args) => keep(await calls.publish(...args)),
    republish: async (...args) => keep(await calls.republish(...args)),
    takeFindings() {
      const said = publishedFindings(kept);
      kept = null;
      return said;
    },
  };
}

/** The places of the guards attached in one graph that give values to the inputs of their actions, as the Mapping tab reads them (ADR-177 P7,
 * editor/mapping-lines-model.js `heldTextsOf`): `{id, reader, guard, input_values}` for each attachment of the graph `graphId` on a node of an
 * action, a stage or an action card of a pipeline (`reader`: that node), whose guard runs an action that declares inputs (`inputsOfGuard`), with the
 * values of the inputs the action declares, in the order it declares them. Left out: a place on the whole graph (it has no card to draw to: it is
 * edited in its dialog), a place of a guard that runs no action with inputs, and a value for a name the action does not declare (it is ignored
 * when the guard fires; the check and the Guards page say so). A place switched off is kept: what it maps is there, and its references can break. */
export function mappedPlaces(guards, graphId, contracts) {
  const found = [];
  for (const guard of guards ?? []) {
    const declared = inputsOfGuard(guard, contracts).map((spec) => spec.name);
    if (!declared.length) continue;
    for (const attachment of guard.attachments ?? []) {
      if ((attachment.graph_id ?? attachment.pipeline_id) !== graphId || isGraphScope(attachment.scope_type) || !attachment.scope_id) continue;
      const given = attachment.input_values && typeof attachment.input_values === "object" ? attachment.input_values : {};
      const values = Object.fromEntries(declared.filter((name) => typeof given[name] === "string" && given[name].trim()).map((name) => [name, given[name]]));
      if (Object.keys(values).length) found.push({ id: attachment.id, reader: attachment.scope_id, guard: guard.name, input_values: values });
    }
  }
  return found.sort((a, b) => a.guard.localeCompare(b.guard) || a.id.localeCompare(b.id));
}

/** The places of the guards attached to one node of the graph `graphId` that take inputs, as the picker of the Mapping tab offers them (ADR-177 P7, editor/mapping-targets-model.js):
 * `{id, guard, scopeType, inputs, input_values}` for each attachment on that node (a node of an action, a stage or an action card), switched on or off, whose guard runs an action that declares
 * inputs (`inputsOfGuard`), by the guard's name. `input_values` is what the place maps now, whole (a write keeps what it does not change). */
export function inputPlacesOf(guards, graphId, nodeId, contracts) {
  const found = [];
  for (const guard of guards ?? []) {
    const inputs = inputsOfGuard(guard, contracts);
    if (!inputs.length) continue;
    for (const attachment of guard.attachments ?? []) {
      if ((attachment.graph_id ?? attachment.pipeline_id) !== graphId || isGraphScope(attachment.scope_type) || attachment.scope_id !== nodeId) continue;
      const values = attachment.input_values && typeof attachment.input_values === "object" ? attachment.input_values : {};
      found.push({ id: attachment.id, guard: guard.name, scopeType: attachment.scope_type, inputs, input_values: { ...values } });
    }
  }
  return found.sort((a, b) => a.guard.localeCompare(b.guard) || a.id.localeCompare(b.id));
}

/** The line on top of the inputs dialog: which action runs (and its version) and where the guard fires. */
export function inputsIntro({ actionName, version, where }) {
  return version ? t("guards.inputs.intro_version", { action: actionName, version, where }) : t("guards.inputs.intro", { action: actionName, where });
}

/** The tooltip and accessible name of the Inputs entry of a guard's row: with the names of the required inputs that have no value. */
export function inputsButtonText(name, missing = []) {
  return missing.length ? t("guards.inputs.button_missing", { name, inputs: missing.join(", ") }) : t("guards.inputs.button", { name });
}

/** Whether an attachment watches nothing for want of a published version of its guard. */
export const isInactive = (attachment) => attachment.guard_published === false;

/** Where an attachment sits, for the usage list: the holder (a pipeline or an action definition) as a link target, and what it watches. */
export function attachmentPlace(attachment) {
  const action = attachment.holder_kind === "action";
  const graph = attachment.graph_id ?? attachment.pipeline_id;
  return {
    href: `${action ? "/actions" : "/pipelines"}/${encodeURIComponent(graph)}`,
    holder: `${t(action ? "guards.scope.definition" : "guards.scope.pipeline")} ${attachment.holder_name}`,
    watches: `${t(`guards.scope.${attachment.scope_type}`)}${attachment.scope_type === "pipeline" || attachment.scope_type === "definition" ? "" : ` ${attachment.scope_name ?? ""}`}`.trim(),
  };
}
