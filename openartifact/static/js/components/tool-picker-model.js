/* The tool picker without the DOM (card 286): the tools of the assistant in two groups, Read and Write, each with a quick-choice switch.
 * The group switch is DERIVED from the single tools, never stored: it is on only when every tool of its group is on; one tool off turns it
 * off at once, all single tools on turn it on. A click on it while off switches the whole group on (also from a partial choice), a click
 * while on switches the whole group off. The two groups do not touch each other. What is saved is only the list of the single names. */

/** @typedef {{name: string, kind: "read" | "write"}} Tool */

/** The names of one group, in the server's order. */
export const groupNames = (tools, kind) => tools.filter((tool) => (tool.kind === "write" ? "write" : "read") === kind).map((tool) => tool.name);

/** The state of a group switch: `on` only when ALL of the group are on; `partial` (some, not all) is a look only, the switch counts as off. */
export function groupState(tools, chosen, kind) {
  const names = groupNames(tools, kind);
  const count = names.filter((name) => chosen.includes(name)).length;
  return { on: names.length > 0 && count === names.length, partial: count > 0 && count < names.length, count, total: names.length };
}

/** The list after a click on a group switch: all of the group on when it was not on, else all of it off; the other group is kept. */
export function toggleGroup(tools, chosen, kind) {
  const names = groupNames(tools, kind);
  const rest = chosen.filter((name) => !names.includes(name));
  return tools.map((tool) => tool.name).filter((name) => (groupState(tools, chosen, kind).on ? false : names.includes(name)) || rest.includes(name));
}

/** The list after a click on one tool, in the server's order. */
export function toggleTool(tools, chosen, name, on) {
  const set = new Set(chosen);
  if (on) set.add(name);
  else set.delete(name);
  return tools.map((tool) => tool.name).filter((n) => set.has(n));
}

/** True when no tool is on at all: the page then says the assistant can only talk. */
export const noneOn = (tools, chosen) => !tools.some((tool) => chosen.includes(tool.name));
