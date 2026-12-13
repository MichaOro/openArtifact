/* The few things a node kind's manifest may name instead of describing (ADR-054): captions and rules that need more than a
 * template. A manifest chooses among these by name (`ui.caption.fn`, a port's `visible_when.fn` and `label_from`, `ui.size_fn`,
 * `ui.group_used_fn`); the names a manifest may use are `CLIENT_FUNCTIONS` in graph/manifest.py, and a test keeps both lists equal. */
import { overridesOf } from "../agents/model.js";
import { short } from "./caption.js";
import { DEFAULT_TREE, countConditions, firstCondition } from "./conditions-model.js";
import { modeOf } from "./edit-fields-model.js";
import { fieldNames, variableNames } from "./reference-completion.js";
import { DEFAULT_SOURCES, summarize } from "./sources-model.js";
import { t } from "../i18n.js";

/** The names of the agents by id, for the caption of an agent node (filled by `rememberAgents`). */
export const agentNames = new Map();

/** Operators that look at the value only (the unary ones of the string, boolean and other types, engine/conditions.py). */
const UNARY = ["is empty", "is not empty", "is true", "is false"];

/** The name of the Else output of a Switch: the one given to it, else `fallback` (the port's own label when it is null). */
export function switchElseLabel(config, fallback = t("editor.view_functions.else")) {
  const name = String(config?.fallback_name ?? "").trim();
  return name ? short(name) : fallback;
}

/** How many rules a Switch has: the stored ones, else the one of the default (mirror of ``rule_count``, engine/switch_rules.py). */
export const ruleCount = (config) => (Array.isArray(config?.rules) ? config.rules.length : 1);

/** Whether an output of a Switch is there: the place of its rule is within the node's rules (mirror of ``switch_case_used``, graph/node_types.py). */
export function switchCaseUsed(config, port) {
  const place = /^case_(\d+)$/.exec(port)?.[1];
  return place !== undefined && Number(place) <= ruleCount(config);
}

export const FUNCTIONS = {
  caption: {
    /** The first condition and how many more there are: `priority equals high (+2)`; "no condition yet" while the first has no value. */
    if_summary(node) {
      const tree = node.config?.conditions ?? DEFAULT_TREE;
      const first = firstCondition(tree);
      if (!first || String(first.left ?? "").trim() === "") return t("editor.view_functions.no_condition_yet");
      const unary = UNARY.includes(first.operator);
      const text = short(`${String(first.left).trim()} ${first.operator}${unary ? "" : ` ${String(first.right ?? "").trim()}`}`.trim());
      const more = countConditions(tree) - 1;
      return more > 0 ? `${text} (+${more})` : text;
    },
    /** How many rules the Switch has, and what it does when none holds when that is not nothing: `3 rules`, `2 rules · Else`. */
    switch_summary(node) {
      const rules = ruleCount(node.config);
      const fallback = node.config?.fallback;
      const after = fallback === "else" ? ` · ${switchElseLabel(node.config)}` : fallback === "rule" ? ` · ${t("editor.view_functions.same_as_a_rule")}` : "";
      return `${rules} ${rules === 1 ? "rule" : "rules"}${after}`;
    },
    /** The first sources a Build Context node builds from ("Title and body, Comments +1 more"). */
    context_summary(node) {
      const say = { empty: t("editor.view_functions.no_source_yet"), more: (n) => t("editor.view_functions.sources_more", { n }) };
      return short(summarize(node.config?.sources ?? DEFAULT_SOURCES, (key) => t(`editor.sources.source.${key}.label`), say));
    },
    /** What an Edit Fields node sets, by its mode: the names of its fields, "JSON: a, b" or "Markdown: name". */
    set_summary(node) {
      const config = node.config;
      const mode = modeOf(config);
      if (mode === "mapping") return short(fieldNames(config?.fields).join(", ")) || t("editor.view_functions.no_field_yet");
      if (mode === "json") {
        const text = String(config?.json ?? "").trim();
        if (!text) return t("editor.view_functions.json_no_key_yet");
        const names = variableNames(config);
        return names.length ? short(`JSON: ${names.join(", ")}`) : t("editor.view_functions.json_not_valid_yet");
      }
      const [name] = variableNames(config);
      return name ? `Markdown: ${name}` : t("editor.view_functions.markdown_no_name_yet");
    },
    /** What an Artifact node does: the operation of the first shape as it always said it ("Delete artifact (off)", "Update artifact · another card"), or
     * operator and resource of the second shape ("Get · Body", "Get · Comment · another card", "Create · Question", "Update · Title", "Delete · Card (off)", "Archive · Card · another card"; ADR-154 to ADR-157). */
    artifact_summary(node) {
      const config = node.config ?? {};
      const another = (name, value) => (config[name] === value ? ` · ${t("editor.view_functions.artifact_another_card")}` : "");
      const operation = config.operation ?? "";
      if (operation === "") {
        const operator = config.operator || "Get";
        const object = config.object || "Comment";
        // a question is what Create writes when it is written as one; the others have a choice of card (a comment, a label put on and a new card have none)
        const written = operator === "Create" && object === "Comment" && config.write_as && config.write_as !== "Comment" ? config.write_as : object;
        // a Delete says it is off until its switch is on, as the first shape's does
        const off = operator === "Delete" && !config.allow_deleting ? ` ${t("editor.view_functions.artifact_off")}` : "";
        return `${operator} · ${written}${off}${["Get", "Update", "Remove", "Archive", "Delete", "Start"].includes(operator) ? another("which_card", "Another artifact") : ""}`;
      }
      const off = operation === "Delete artifact" && !config.allow_delete ? ` ${t("editor.view_functions.artifact_off")}` : "";
      const reach = operation === "Update artifact" || operation === "Archive artifact" ? another("target", "Another artifact") : "";
      return `${operation}${off}${reach}`;
    },
    /** The agent's name and how many settings the node overrides. */
    agent_summary(node, view) {
      const id = node.config?.agent_id;
      if (!id) return t("editor.view_functions.no_agent_yet");
      const own = overridesOf(node.config, view.settings).length;
      // an execution's frozen node carries its agent; the editor knows the names of the list
      return `${node.agent?.name ?? agentNames.get(id) ?? "agent"}${own ? ` · ${own} override${own === 1 ? "" : "s"}` : ""}`;
    },
  },
  /** The outputs beyond the rules are not there; the others (Else, On Fail) have a setting of their own that shows them. */
  visible: {
    switch_case_used: (node, port) => !port.startsWith("case_") || switchCaseUsed(node.config, port),
  },
  /** An output is shown by the name of its rule, or the name given to the Else output; null: the port's own label ("Case 3", "Else"). */
  label: {
    switch_case_label(node, port) {
      if (port === "else") return switchElseLabel(node.config, null);
      const place = /^case_(\d+)$/.exec(port)?.[1];
      const name = place === undefined ? "" : String(node.config?.rules?.[Number(place) - 1]?.name ?? "").trim();
      return name ? short(name) : null;
    },
  },
  /** The card grows with its visible outputs. */
  size: {
    switch_size(node, view) {
      const visible = view.outputs.filter((p) => view.isVisible(node, p.name)).length;
      return { width: 250, height: Math.max(84, 26 * visible + 20) };
    },
  },
  /** A setting group of the dialog is open when it is "Case N" and that output is there; null: the kind does not know the group. */
  group_used: {
    switch_group_used(node, group) {
      const n = group.match(/^Case (\d+)$/)?.[1];
      return n ? switchCaseUsed(node.config, `case_${n}`) : null;
    },
  },
};
