/* The client module of a field type (ADR-131, addendum 29): the slot `openartifact.artifact-fields.field-types` calls the default export once when the
 * page loads. The type is a preset of a built-in type (the server knows text, number, boolean and choice): `{value, label, base, preset?}`. The editor
 * offers it after its own types; choosing it gives a number field from 0 to 100 that takes whole numbers only. */
export default function (ctx) {
  return { value: "notes-percent", label: ctx.t("notes.field.percent"), base: "number", preset: { min_value: 0, max_value: 100, integer_only: true } };
}
