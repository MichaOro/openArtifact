/* The slot of the flow page of one execution (ADR-131, addendum 21): `openartifact.execution-flow.panels`, the registers of the side panel
 * (Overview, Trace, Context). No DOM here, so a test can read the list: tests/test_executions_slots.py compares it with the server's region
 * (openartifact/ui/regions/executions.py).
 *
 * The server draws the tab and the tab panel of every part; the module of a part of another distribution fills its panel. Its facade `ctx`
 * (registry.js adds `key` and `uiApi`):
 *   t(key, params)      the translation of a text (i18n.js)
 *   request(url, opts)  a call of the API (http.js)
 *   panel(key)          the element of the tab panel of a register (div#ef-tabpanel-<key>; `ctx.key` is the part's own)
 *   show(key)           open a register
 * and it returns { render({ execution, visit, selected }) } (or nothing): called every time the panel is drawn, with the execution
 * (the API's summary of it), the visit shown and the id of the node selected (or null). */
export const PANELS_SLOT = "openartifact.execution-flow.panels";
export const BUILTIN_PANELS = ["overview", "trace", "context"];

/** The built-in registers are drawn by FlowPanel itself (they share what it knows), so their factories give nothing; the keys are the server's. */
export function panelFactories() {
  const factories = Object.fromEntries(BUILTIN_PANELS.map((key) => [key, () => undefined]));
  const keys = Object.keys(factories);
  if (keys.join() !== BUILTIN_PANELS.join()) throw new Error(`${PANELS_SLOT}: the factories (${keys}) are not the built-in panels (${BUILTIN_PANELS})`);
  return factories;
}
