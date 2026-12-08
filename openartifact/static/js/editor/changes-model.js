/* The list of changes of the Artifact node's Update and Create (ADR-111), as data: what can be added, and what is wrong with a list. The
 * rules are the server's (graph/artifact_changes.py `normalise`): a change that is not repeatable is there once, a label is not both added
 * and removed, Set parent and Remove parent (Pin and Unpin) are not both there, a field is set once. A row without its value yet is fine
 * here (the editor saves every row at once); the run says what is missing. */

/** Changes that cannot be in one list together. */
const EXCLUSIVE = [
  ["parent", "no_parent"],
  ["pin", "unpin"],
];

/** Whether a changes setting lists what a NEW card gets: the list of Create artifact (first shape) and the New card of Create Card (second shape). */
export const makesCard = (settingKey, config) => settingKey === "new_card" || config?.operation === "Create artifact";

export const specOf = (specs, key) => specs.find((spec) => spec.key === key) ?? null;

/** The changes the add menu offers: a repeatable one always, another one while it is not in the list and nothing it excludes is;
 * `creating` (Create artifact): only those a new card can take. */
export function available(list, specs, creating = false) {
  const used = new Set(list.map((row) => row.change));
  const blocked = new Set(EXCLUSIVE.flatMap(([a, b]) => (used.has(a) ? [b] : used.has(b) ? [a] : [])));
  return specs.filter((spec) => (spec.repeat || !used.has(spec.key)) && !blocked.has(spec.key) && (!creating || spec.on_create));
}

/** The list with a new row of `spec` at its end (empty value, and an empty field name for Set field). */
export function addChange(list, spec) {
  const row = { change: spec.key };
  if (spec.field) row.field = "";
  if (spec.value) row.value = "";
  return [...list, row];
}

export const removeChange = (list, index) => list.filter((_, i) => i !== index);

export function moveChange(list, from, to) {
  const next = [...list];
  const [row] = next.splice(from, 1);
  next.splice(to, 0, row);
  return next;
}

/** The list with one part (`value` or `field`) of a row set. */
export const setPart = (list, index, part, text) => list.map((row, i) => (i === index ? { ...row, [part]: text } : row));

/** What is wrong with the list as a code and its parameters for the words (`null`: nothing). */
export function listProblem(list, specs, max = 40) {
  if (list.length > max) return { code: "too_many", params: { max } };
  const seen = new Set();
  const fields = new Set();
  const labels = { add_label: new Set(), remove_label: new Set() };
  for (const row of list) {
    const spec = specOf(specs, row.change);
    if (!spec) return { code: "unknown", params: { change: String(row.change) } };
    if (!spec.repeat && seen.has(spec.key)) return { code: "twice", params: { label: spec.label } };
    seen.add(spec.key);
    const name = (row.field ?? "").trim();
    if (spec.field && name) {
      if (fields.has(name)) return { code: "field_twice", params: { field: name } };
      fields.add(name);
    }
    if (labels[spec.key] && (row.value ?? "").trim()) labels[spec.key].add(row.value.trim().toLowerCase());
  }
  const both = [...labels.add_label].find((name) => labels.remove_label.has(name));
  if (both) return { code: "label_both", params: { label: both } };
  for (const [a, b] of EXCLUSIVE)
    if (seen.has(a) && seen.has(b)) return { code: "exclusive", params: { a: specOf(specs, a).label, b: specOf(specs, b).label } };
  return null;
}
