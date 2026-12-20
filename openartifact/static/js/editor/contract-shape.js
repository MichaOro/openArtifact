/** What the editor keeps of the contract of a definition a node places (`GET .../contract`, one entry of `GET .../contracts`): the inputs, and
 * the names, the list names and the fields of the outputs. */
export function contractOf(found) {
  const outputs = found?.outputs ?? [];
  return {
    inputs: found?.inputs ?? [],
    outputs: outputs.map((o) => o.name),
    lists: outputs.filter((o) => o.type === "list").map((o) => o.name),
    fields: outputs.map((o) => ({ name: o.name, type: o.type, description: o.description })),
  };
}
