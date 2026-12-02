/* The widget `tool-picker` (cards 286 and 292): the tools of the assistant as a tree, provider (OpenArtifact, GitHub), then access (Read,
 * Write), then, for OpenArtifact, the area (cards, pipelines, agents, guards, handbook), each level an accordion (a button with `aria-expanded`) with a switch and a count, the tools themselves one tick box each. The
 * options come from the server (`provider`, `kind` read or write, `area`, `description`), so the list cannot drift from the registry. Every switch
 * is derived from the single boxes (components/tool-picker-model.js): on only when all below it are on, off as soon as one is not. */
import { Checkbox } from "./checkbox.js";
import { registerWidget } from "./form-widgets.js";
import { icon } from "./icons.js";
import { createSwitch, Switch } from "./switch.js";
import { noneOn, scopeState, toggleScope, toggleTool, toolTree } from "./tool-picker-model.js";
import { t } from "../i18n.js";

let nextId = 0;

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

const providerLabel = (provider) => {
  if (provider === "openartifact") return t("settings.assistant.provider_openartifact");
  if (provider === "github") return t("settings.assistant.provider_github");
  return provider; // a provider the page does not know yet is shown by its id
};
const areaLabel = (area) => {
  if (area === "cards") return t("settings.assistant.area_cards");
  if (area === "pipelines") return t("settings.assistant.area_pipelines");
  if (area === "agents") return t("settings.assistant.area_agents");
  if (area === "guards") return t("settings.assistant.area_guards");
  if (area === "handbook") return t("settings.assistant.area_handbook");
  return area; // an area the page does not know yet is shown by its id
};
const accessLabel = (kind) => (kind === "write" ? t("settings.assistant.tools_access_write") : t("settings.assistant.tools_access_read"));

registerWidget("tool-picker", (ctx) => {
  const tools = ctx.options.map((o) => ({ name: o.value, kind: o.kind === "write" ? "write" : "read", provider: o.provider || "openartifact", area: o.area || null, description: o.description ?? o.title ?? "" }));
  let chosen = tools.map((tool) => tool.name).filter((name) => (ctx.value ?? []).includes(name));
  const root = make("div", "tp");
  const boxes = new Map();
  const heads = [];
  const hint = make("p", "tp__hint");
  hint.setAttribute("role", "status");

  const apply = (next) => {
    chosen = next;
    ctx.set([...chosen]);
    refresh();
  };

  function refresh() {
    for (const [name, box] of boxes) box.checked = chosen.includes(name);
    for (const head of heads) {
      const state = scopeState(tools, chosen, head.scope);
      head.control.on = state.on; // a partial choice is off; only the look is dimmed
      head.control.button.classList.toggle("tp__switch--partial", state.partial);
      head.count.textContent = t("settings.assistant.tools_count", { on: state.count, total: state.total });
    }
    hint.hidden = !noneOn(tools, chosen);
  }

  /** One accordion level: the head (toggle button with its label, the count, the switch of the scope) and the body it opens. */
  function level(scope, label, depth) {
    const id = (nextId += 1);
    const section = make("div", `tp__level tp__level--${depth}`);
    const head = make("div", "tp__head");
    const toggle = make("button", "button button--ghost button--sm tp__toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-controls", `tp-body-${id}`);
    const text = make("span", "tp__label", label);
    text.id = `tp-label-${id}`;
    toggle.append(icon("chevron-right", "tp__chevron"), text);
    const count = make("span", "tp__count");
    const button = createSwitch(text.id);
    button.dataset.toolScope = [scope.provider, scope.kind, scope.area].filter(Boolean).join(":");
    const control = new Switch(button, { onChange: () => apply(toggleScope(tools, chosen, scope)) });
    head.append(toggle, count, button);
    const body = make("div", "tp__body");
    body.id = `tp-body-${id}`;
    body.hidden = true;
    toggle.addEventListener("click", () => {
      const open = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", String(open));
      body.hidden = !open;
    });
    heads.push({ scope, control, count });
    section.append(head, body);
    return { section, body };
  }

  function row(tool) {
    const el = make("div", "tp__row");
    const box = new Checkbox({ label: tool.name, checked: chosen.includes(tool.name), onChange: (on) => apply(toggleTool(tools, chosen, tool.name, on)) });
    box.input.dataset.choice = tool.name;
    box.input.dataset.fieldKey = ctx.field.key;
    box.input.dataset.focusKey = `${ctx.field.key}:${tool.name}`;
    boxes.set(tool.name, box);
    el.append(box.element);
    if (tool.description) {
      const text = tool.description.replaceAll("``", "");
      const desc = make("span", "tp__desc", text);
      desc.title = text; // one line in the list, the whole text on hover
      el.append(desc);
    }
    return el;
  }

  for (const { provider, access } of toolTree(tools)) {
    const top = level({ provider }, providerLabel(provider), "provider");
    top.section.dataset.toolProvider = provider;
    for (const { kind, areas, loose } of access) {
      const sub = level({ provider, kind }, accessLabel(kind), "access");
      sub.section.dataset.toolAccess = kind;
      for (const { area, names } of areas) {
        const group = level({ provider, kind, area }, areaLabel(area), "area");
        group.section.dataset.toolArea = area;
        for (const name of names) group.body.append(row(tools.find((tool) => tool.name === name)));
        sub.body.append(group.section);
      }
      for (const name of loose) sub.body.append(row(tools.find((tool) => tool.name === name)));
      top.body.append(sub.section);
    }
    root.append(top.section);
  }
  hint.textContent = t("settings.assistant.tools_none_on");
  root.append(hint);
  refresh();
  return { el: root, control: null };
});
