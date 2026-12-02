/* The tool picker without the DOM (cards 286 and 292): the tools of the assistant in a tree, provider (OpenArtifact, GitHub), then access
 * (Read, Write), then, for a provider that has them (OpenArtifact), the area (cards, pipelines, agents, guards, handbook). Every switch of the tree is DERIVED from the single tools, never stored: it is on only when every tool below it is on; one
 * tool off turns it off at once, all single tools on turn it on. A click on it while off switches everything below it on (also from a
 * partial choice), a click while on switches it all off. Siblings do not touch each other. What is saved is only the list of the names. */

/** @typedef {{name: string, kind: "read" | "write", provider?: string, area?: string | null}} Tool */
/** @typedef {{provider?: string, kind?: "read" | "write", area?: string}} Scope what a switch stands for: a provider, one of its accesses, an area of one, or (no provider) an access of all */

const DEFAULT_PROVIDER = "openartifact";
const kindOf = (tool) => (tool.kind === "write" ? "write" : "read");
const providerOf = (tool) => tool.provider || DEFAULT_PROVIDER;
/** The areas in the order the page shows them; an area the page does not know yet follows, in the order it first appears. */
export const AREA_ORDER = ["cards", "pipelines", "agents", "guards", "handbook"];

/** The names below a switch, in the server's order. */
export const scopeNames = (tools, scope) =>
  tools.filter((tool) => (!scope.provider || providerOf(tool) === scope.provider) && (!scope.kind || kindOf(tool) === scope.kind) && (!scope.area || tool.area === scope.area)).map((tool) => tool.name);

const byAreaOrder = (areas) => {
  const rank = (area) => (AREA_ORDER.includes(area) ? AREA_ORDER.indexOf(area) : AREA_ORDER.length);
  return [...areas].sort((a, b) => rank(a) - rank(b)); // stable: unknown areas keep their order of appearance
};

/** The tree to draw: providers in the order they first appear, each with its accesses (Read, then Write) that have a tool; an access holds
 * its areas (those with a tool, in the fixed order) and `loose`, the tools without an area (a provider without areas has only these). */
export function toolTree(tools) {
  const providers = [...new Set(tools.map(providerOf))];
  return providers.map((provider) => ({
    provider,
    names: scopeNames(tools, { provider }),
    access: ["read", "write"]
      .map((kind) => {
        const here = tools.filter((tool) => providerOf(tool) === provider && kindOf(tool) === kind);
        const areas = byAreaOrder([...new Set(here.map((tool) => tool.area).filter(Boolean))]);
        return {
          kind,
          names: here.map((tool) => tool.name),
          areas: areas.map((area) => ({ area, names: scopeNames(tools, { provider, kind, area }) })),
          loose: here.filter((tool) => !tool.area).map((tool) => tool.name),
        };
      })
      .filter((a) => a.names.length),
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
