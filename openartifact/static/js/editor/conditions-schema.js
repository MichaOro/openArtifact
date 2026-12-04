/* What the Conditions dialog of an If node is made from (card #451). The types and the operators of each type are the server's: the `conditions` setting
 * describes them (`value_types`, GET /api/node-types, engine/conditions.py `operators_by_type`) and its limits (`limits`); this file adds the words
 * (a type's name, an operator's name in the language of the page, the hint under a row) and what the dialog says about a row. It makes the schema
 * of the rule builder's `expression` rows (components/expression-model.js) and has no list of operators of its own. */
import { FUNCTIONS } from "./view-functions.js";
import { countConditions } from "../components/expression-model.js";
import { t, tn } from "../i18n.js";

/** From this depth on the dialog asks "Are you sure?" before it adds a group (a hint; the server's limit is `limits.max_depth`). */
export const CONFIRM_DEPTH = 4;

/** The settings that are made in the dialog and not in the inspector, by the type of the setting that opens it: the node's case switch is only about strings. */
const DIALOG_SETTINGS = { conditions: ["case_sensitive"] };

/** The keys of the settings the dialog of a setting of this type holds (the inspector leaves them out, so nothing is set in two places). */
export const dialogSettings = (type) => DIALOG_SETTINGS[type] ?? [];

/** The name of a type in the language of the page; the server's name when the language file has none (`t` gives the key back then). */
export function typeLabel(key) {
  const text = t(`editor.conditions.type.${key}`);
  return text === `editor.conditions.type.${key}` ? key : text;
}

/** The name of an operator in the language of the page; a sign (`=`, `≥`) or an operator the file does not know is shown as the server names it. */
export function operatorLabel(operator) {
  if (!/^[a-z ]+$/.test(operator.name)) return operator.label;
  const slug = operator.name.replaceAll(" ", "_");
  const text = t(`editor.conditions.operator.${slug}`);
  return text === `editor.conditions.operator.${slug}` ? operator.label : text;
}

/** A condition whose value is empty compares nothing: the check of the server says so as a warning, and the dialog says it on the row as it is typed. */
export function emptyValueProblem(condition) {
  return String(condition.left ?? "").trim() === "" ? { level: "warning", text: t("editor.conditions.value_empty") } : null;
}

/**
 * The schema of the rule builder for the conditions of an If node.
 * @param {{value_types: Record<string, {name: string, label: string, unary: boolean}[]>, limits: {max_depth: number, max_conditions: number}}} setting the server's description
 */
export function expressionSpec(setting) {
  return {
    types: Object.entries(setting.value_types).map(([key, operators]) => ({
      key,
      label: typeLabel(key),
      operators: operators.map((o) => ({ key: o.name, label: operatorLabel(o), unary: o.unary })),
      ...(key === "number" ? { hint: t("editor.conditions.hint.number") } : {}),
      ...(key === "datetime" ? { hint: t("editor.conditions.hint.datetime"), insert: "${now}" } : {}),
      ...(key === "array" || key === "object" ? { hint: t(`editor.conditions.hint.${key}`) } : {}),
    })),
    placeholder: "${var.name}",
    maxDepth: setting.limits.max_depth,
    maxConditions: setting.limits.max_conditions,
    confirmDepth: CONFIRM_DEPTH,
    problem: emptyValueProblem,
  };
}

/** The line in the footer about the rows that have a problem: errors and warnings counted, or that the tree itself is not valid. */
export function footerText(problems) {
  if (problems.get("")?.level === "error") return t("editor.conditions.footer.tree");
  const rows = [...problems].filter(([path]) => path !== "").map(([, problem]) => problem);
  const errors = rows.filter((p) => p.level === "error").length;
  const warnings = rows.length - errors;
  if (errors && warnings) return t("editor.conditions.footer.both", { errors, warnings });
  if (errors) return tn("editor.conditions.footer.errors", errors);
  if (warnings) return tn("editor.conditions.footer.warnings", warnings);
  return "";
}

/** What the inspector shows of the setting: the first condition and a count (the words of the card), and how many conditions there are and what the top group asks. */
export function summaryOf(tree) {
  const text = FUNCTIONS.caption.if_summary({ config: { conditions: tree } });
  const count = countConditions(tree);
  const detail = tn("editor.conditions.summary", count);
  return { text, detail: count > 1 ? `${detail}, ${t(`editor.conditions.mode.${tree.mode === "any" ? "any" : "all"}`)}` : detail };
}
