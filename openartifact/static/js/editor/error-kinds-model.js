/* Which text settings of a condition offer the error kinds (ADR-111), without a DOM. The kinds are the keywords a failed node names its failure by
 * (`${(Node).error_kind}`): when the text a condition compares ends in that reference, the value it is compared with is offered from the list,
 * free text still allowed (the list is a hint, the server never refuses another text). */

/** The key of the setting whose text a setting is compared with: the value of a comparison of an If node (`right_N` against `left_N`) and the
 * cases of a Switch node (`case_N` against `value`); null for every other setting. */
export function comparedWith(key) {
  const right = /^right_(\d+)$/.exec(key);
  if (right) return `left_${right[1]}`;
  if (/^case_\d+$/.test(key)) return "value";
  return null;
}

/** Whether a text is (or holds) the reference to the error kind of a node, in any spelling of a reference (name, parentheses or id). */
export function mentionsErrorKind(text) {
  return /\.error_kind\}/.test(String(text ?? ""));
}

/** Whether the setting `key` of a node with this config is compared with an error kind, so that the kinds are offered for it. */
export function offersErrorKinds(config, key) {
  const left = comparedWith(key);
  return left !== null && mentionsErrorKind(config?.[left]);
}

/** The options of the list: `{value, label}` for every kind the server named, the label as the language files have it. */
export function kindOptions(kinds, label) {
  return kinds.map((entry) => ({ value: entry.kind, label: label(entry.kind) }));
}
