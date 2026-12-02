/* The tool picker without the DOM (cards 286 and 292): the tools of the assistant in a tree, provider (OpenArtifact, GitHub) then access
 * (Read, Write). Every switch of the tree is DERIVED from the single tools, never stored: it is on only when every tool below it is on; one
 * tool off turns it off at once, all single tools on turn it on. A click on it while off switches everything below it on (also from a
 * partial choice), a click while on switches it all off. Siblings do not touch each other. What is saved is only the list of the names. */

/** @typedef {{name: string, kind: "read" | "write", provider?: string}} Tool */
/** @typedef {{provider?: string, kind?: "read" | "write"}} Scope what a switch stands for: a provider, one of its accesses, or (no provider) an access of all */

const DEFAULT_PROVIDER = "openartifact";
const kindOf = (tool) => (tool.kind === "write" ? "write" : "read");
const providerOf = (tool) => tool.provider || DEFAULT_PROVIDER;

/** The names below a switch, in the server's order. */
export const scopeNames = (tools, scope) =>
  tools.filter((tool) => (!scope.provider || providerOf(tool) === scope.provider) && (!scope.kind || kindOf(tool) === scope.kind)).map((tool) => tool.name);

/** The tree to draw: providers in the order they first appear, each with its accesses (Read, then Write) that have a tool. */
export function toolTree(tools) {
  const providers = [...new Set(tools.map(providerOf))];
  return providers.map((provider) => ({
    provider,
    names: scopeNames(tools, { provider }),
    access: ["read", "write"].map((kind) => ({ kind, names: scopeNames(tools, { provider, kind }) })).filter((a) => a.names.length),
  }));
}

/** The state of a switch: `on` only when ALL below it are on; `partial` (some, not all) is a look only, the switch counts as off. */
export function scopeState(tools, chosen, scope) {
  const names = scopeNames(tools, scope);
  const count = names.filter((name) => chosen.includes(name)).length;
  return { on: names.length > 0 && count === names.length, partial: count > 0 && count < names.length, count, total: names.length };
}

/** The list after a click on a switch: all below it on when it was not on, else all off; everything else is kept. */
export function toggleScope(tools, chosen, scope) {
  const names = scopeNames(tools, scope);
  const on = scopeState(tools, chosen, scope).on;
  return tools.map((tool) => tool.name).filter((name) => (names.includes(name) ? !on : chosen.includes(name)));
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
