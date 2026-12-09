/* Which text settings of a comparison offer the error kinds (ADR-112), without a DOM. The kinds are the keywords a failed node names its failure by
 * (`${(Node).error_kind}`): when the text a condition compares ends in that reference, the value it is compared with is offered from the list,
 * free text still allowed (the list is a hint, the server never refuses another text). The windows of the If and the Switch offer it for the text of a condition
 * (editor/conditions-panel.js, editor/switch-panel.js), by `mentionsErrorKind` of the text on the left of that condition. */

/** Whether a text is (or holds) the reference to the error kind of a node, in any spelling of a reference (name, parentheses or id). */
export function mentionsErrorKind(text) {
  return /\.error_kind\}/.test(String(text ?? ""));
}

/** The options of the list: `{value, label}` for every kind the server named, the label as the language files have it. */
export function kindOptions(kinds, label) {
  return kinds.map((entry) => ({ value: entry.kind, label: label(entry.kind) }));
}
