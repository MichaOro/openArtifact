/* The widget `tool-picker` (card 286): the tools of the assistant as a quick choice per group and one tick box per tool. The options
 * come from the server (`kind` read or write, `description`), so the list cannot drift from the registry. The group switch is derived
 * from the single boxes (components/tool-picker-model.js): on only when all of its group are on, off as soon as one is not. */
import { Checkbox } from "./checkbox.js";
import { registerWidget } from "./form-widgets.js";
import { groupState, noneOn, toggleGroup, toggleTool } from "./tool-picker-model.js";
import { t } from "../i18n.js";

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

const GROUPS = [
  { kind: "read", label: () => t("settings.assistant.tools_all_read") },
  { kind: "write", label: () => t("settings.assistant.tools_all_write") },
];

registerWidget("tool-picker", (ctx) => {
  const tools = ctx.options.map((o) => ({ name: o.value, kind: o.kind === "write" ? "write" : "read", description: o.description ?? o.title ?? "" }));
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
      const state = groupState(tools, chosen, head.kind);
      head.box.checked = state.on; // a partial choice is off; only the look is dimmed
      head.box.element.classList.toggle("tp__all--partial", state.partial);
      head.count.textContent = t("settings.assistant.tools_count", { on: state.count, total: state.total });
    }
    hint.hidden = !noneOn(tools, chosen);
  }

  for (const { kind, label } of GROUPS) {
    const names = tools.filter((tool) => tool.kind === kind);
    if (!names.length) continue;
    const section = make("div", "tp__group");
    const head = make("div", "tp__head");
    const all = new Checkbox({ label: label(), checked: false, onChange: () => apply(toggleGroup(tools, chosen, kind)) });
    all.input.dataset.toolGroup = kind;
    all.element.classList.add("tp__all");
    const count = make("span", "tp__count");
    head.append(all.element, count);
    heads.push({ kind, box: all, count });
    const list = make("div", "tp__list");
    for (const tool of names) {
      const row = make("div", "tp__row");
      const box = new Checkbox({ label: tool.name, checked: chosen.includes(tool.name), onChange: (on) => apply(toggleTool(tools, chosen, tool.name, on)) });
      box.input.dataset.choice = tool.name;
      box.input.dataset.fieldKey = ctx.field.key;
      box.input.dataset.focusKey = `${ctx.field.key}:${tool.name}`;
      boxes.set(tool.name, box);
      row.append(box.element);
      if (tool.description) {
        const text = tool.description.replaceAll("``", "");
        const desc = make("span", "tp__desc", text);
        desc.title = text; // one line in the list, the whole text on hover
        row.append(desc);
      }
      list.append(row);
    }
    section.append(head, list);
    root.append(section);
  }
  hint.textContent = t("settings.assistant.tools_none_on");
  root.append(hint);
  refresh();
  return { el: root, control: null };
});
