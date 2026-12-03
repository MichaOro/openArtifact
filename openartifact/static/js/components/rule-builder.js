/* A rule builder: conditions in groups that say "all" (AND) or "any" (OR) of their items hold, groups inside groups,
 * each condition a field, an operator and a value. What the fields are is the schema's (see rule-model.js); the
 * builder knows nothing about executions or lanes, so any list that filters or deletes by rules can use it.
 *
 *   const builder = new RuleBuilder(element, schema, { onChange: (tree) => ... });
 *   builder.load(tree);  builder.read();
 *
 * A schema with `expression` (components/expression-model.js; the conditions of an If node, card #451) has rows of another kind: a text, a type,
 * an operator of that type and a text to compare with (none for an operator that needs none). Everything around the rows is the same: the groups,
 * the buttons that add, the bins. What is different: a new group holds one condition, the last condition of the tree cannot be removed, the
 * limits are the schema's (a group deeper than `confirmDepth` is first asked about through `confirm`, a hint and no ban), and a row can carry a
 * problem line: `setProblems(map)` from outside (a place of the server, `items[1]`, to `{level, text}`) and the schema's own `problem(condition)`
 * as it is typed. `decorate(input, role, condition)` lets the page add what only it knows to a text field (the suggestions for `${...}`).
 */
import { icon } from "./icons.js";
import * as model from "./rule-model.js";
import * as expression from "./expression-model.js";
import { t } from "../i18n.js";

let count = 0;

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

function select(label, options, value, onChange) {
  const el = make("select", "field__control rb-select");
  el.setAttribute("aria-label", label);
  for (const [optionValue, text] of options) el.append(new Option(text, optionValue));
  el.value = value;
  const named = () => (el.title = el.selectedOptions?.[0]?.textContent ?? ""); // the whole name, also where it is cut
  named();
  el.addEventListener("change", () => {
    named();
    onChange(el.value);
  });
  return el;
}

export class RuleBuilder {
  /**
   * @param {HTMLElement} root
   * @param {{fields: object[]}} schema
   * @param {{onChange?: (tree: object) => void, maxDepth?: number, maxConditions?: number}} [options]
   */
  constructor(root, schema, { onChange = () => {}, maxDepth = 4, maxConditions = 50, confirm = null, decorate = null } = {}) {
    this.root = root;
    this.schema = schema;
    this.expression = schema.expression ?? null;
    this.onChange = onChange;
    this.maxDepth = this.expression?.maxDepth ?? maxDepth;
    this.maxConditions = this.expression?.maxConditions ?? maxConditions;
    this.confirm = confirm;
    this.decorate = decorate;
    this.external = new Map(); // problems told from outside, by place (`items[1]`); any change of the tree drops them
    this.lines = new Map(); // the problem line of each row of the drawn tree, by place
    this.id = `rb-${(count += 1)}`;
    this.tree = model.emptyGroup();
    root.classList.add("rb");
    if (this.expression) root.classList.add("rb--expression");
  }

  load(tree) {
    this.tree = tree ?? (this.expression ? expression.newGroup(this.expression, "all") : model.emptyGroup());
    this.#draw();
  }

  read() {
    return this.tree;
  }

  /** Show the problems of the places the server named (`Map` of `items[1]` to `{level, text}`); the rows named get a line, the others none. */
  setProblems(problems) {
    this.external = new Map(problems);
    this.#showProblems();
  }

  #change(tree, focus = null) {
    this.tree = tree;
    this.external.clear(); // the places have moved or the row was changed: what the server said is no longer about it
    this.#draw(focus);
    this.onChange(this.tree);
  }

  /** Draw again; the control that was changed (`focus`, a data-key) gets the focus back. */
  #draw(focus = null) {
    const active = document.activeElement;
    const key = focus ?? (this.root.contains(active) ? active.dataset?.rbKey : null);
    this.lines.clear();
    this.root.replaceChildren(this.#group(this.tree, []));
    this.#showProblems();
    if (key) this.root.querySelector(`[data-rb-key="${key}"]`)?.focus();
  }

  /** The problem lines of the rows: what the server said (an error), else what the schema's check finds (a warning); a row without one has its line hidden. */
  #showProblems() {
    if (!this.expression) return;
    const found = expression.problemsOf(this.expression, this.tree);
    for (const [key, { row, line, input }] of this.lines) {
      const problem = this.external.get(key) ?? found.get(key) ?? null;
      row.dataset.problem = problem?.level ?? "";
      line.hidden = !problem;
      line.textContent = problem ? `${t(`components.rule_builder.problem.${problem.level}`)}: ${problem.text}` : "";
      if (problem?.level === "error") input.setAttribute("aria-invalid", "true");
      else input.removeAttribute("aria-invalid");
    }
  }

  #group(group, path) {
    const card = make("div", "rb-group");
    card.dataset.mode = group.mode;
    card.setAttribute("role", "group");
    const head = make("div", "rb-group__head");
    head.append(
      select(t("components.rule_builder.group_mode"), [["all", t("components.rule_builder.all_of")], ["any", t("components.rule_builder.any_of")]], group.mode, (mode) => this.#change(model.setMode(this.tree, path, mode), `mode-${path.join("-")}`)),
    );
    head.lastChild.dataset.rbKey = `mode-${path.join("-")}`;
    if (path.length) head.append(this.#remove(path, t("components.rule_builder.remove_group")));
    const items = make("div", "rb-items");
    group.items.forEach((item, i) => items.append(item.type === "group" ? this.#group(item, [...path, i]) : this.#row(item, [...path, i])));
    const foot = make("div", "rb-group__foot");
    const first = `${this.expression ? "left" : "field"}-${[...path, group.items.length].join("-")}`;
    const addCondition = this.#button(t("components.rule_builder.add_condition"), "plus", () => {
      const made = this.expression ? expression.newCondition(this.expression) : model.newCondition(this.schema);
      this.#change(model.addItem(this.tree, path, made), first);
    });
    const full = model.countConditions(this.tree) >= this.maxConditions;
    addCondition.disabled = full;
    if (full) addCondition.title = t("components.rule_builder.condition_limit", { max: this.maxConditions });
    foot.append(addCondition);
    const nests = this.expression ? expression.canNest(path, this.maxDepth) : model.canNest(this.tree, path, this.maxDepth);
    if (nests) foot.append(this.#button(t("components.rule_builder.add_group"), "layers", () => this.#addGroup(path, group.items.length)));
    card.append(head, items, foot);
    if (!group.items.length && !path.length) items.append(make("p", "rb-empty", t("components.rule_builder.no_conditions_yet")));
    return card;
  }

  /** A group inside the group at `path` (`count` items are in it). In an expression builder a deep one is asked about first, and holds a condition. */
  #addGroup(path, count) {
    if (!this.expression) return this.#change(model.addItem(this.tree, path, model.emptyGroup("any")));
    const add = () => this.#change(model.addItem(this.tree, path, expression.newGroup(this.expression)));
    const focus = () => this.root.querySelector(`[data-rb-key="left-${[...path, count, 0].join("-")}"]`)?.focus();
    if (this.confirm && expression.asksBeforeNesting(path, this.expression.confirmDepth ?? Infinity)) {
      this.confirm({ title: t("editor.conditions.nest_title"), message: t("editor.conditions.nest_message"), confirmLabel: t("editor.conditions.nest_confirm"), tone: "primary", onConfirm: async () => add(), onClose: focus });
      return undefined;
    }
    add();
    focus();
    return undefined;
  }

  /** The bin of a group or a condition; in an expression builder it is off where the tree would be left without a condition. */
  #remove(path, label) {
    const bin = make("button", "icon-button icon-button--sm is-danger");
    bin.type = "button";
    bin.title = label;
    bin.setAttribute("aria-label", label);
    bin.append(icon("trash"));
    if (this.expression) {
      const last = !expression.canRemove(this.tree, path);
      bin.disabled = last;
      if (last) bin.title = t("components.rule_builder.last_condition");
      bin.addEventListener("click", () => this.#change(expression.removeItem(this.tree, path)));
    } else bin.addEventListener("click", () => this.#change(model.removeItem(this.tree, path)));
    return bin;
  }

  #button(text, glyph, onClick) {
    const button = make("button", "button button--ghost button--sm rb-add");
    button.type = "button";
    button.append(icon(glyph), document.createTextNode(text));
    button.addEventListener("click", onClick);
    return button;
  }

  /** A row of an expression builder: the text, the type, the operator of that type, the text to compare with (not for an operator that needs none) and the bin;
   * under it the hint of the type and the problem line. A text is typed without drawing again; a choice of type or operator draws the row again (the operators
   * of the type are another list, the compare field comes or goes) and the control keeps the focus by its key. */
  #expressionRow(condition, path) {
    const spec = this.expression;
    const where = path.join("-");
    const place = expression.pathKey(path);
    const type = spec.types.find((candidate) => candidate.key === condition.value_type) ?? spec.types[0];
    const row = make("div", "rb-row rb-row--expression");
    row.dataset.path = place;
    row.dataset.type = type.key;
    let current = condition;
    const edit = (next) => {
      this.tree = model.replaceItem(this.tree, path, next);
      current = next;
      this.external.delete(place);
      this.#showProblems();
      this.onChange(this.tree);
    };
    const text = (side, label, className, key) => {
      const input = Object.assign(make("input", `field__control rb-text ${className}`), { type: "text", value: current[side] ?? "", autocomplete: "off", spellcheck: false });
      input.setAttribute("aria-label", label);
      input.dataset.rbKey = `${key}-${where}`;
      input.placeholder = side === "left" ? (spec.placeholder ?? "") : "";
      input.addEventListener("input", () => edit(expression.withText(current, side, input.value)));
      this.decorate?.(input, side, () => current);
      return input;
    };
    const left = text("left", t("components.rule_builder.value"), "rb-left", "left");
    const types = select(t("components.rule_builder.type"), spec.types.map((candidate) => [candidate.key, candidate.label]), type.key, (key) => this.#change(model.replaceItem(this.tree, path, expression.withType(spec, current, key)), `type-${where}`));
    types.dataset.rbKey = `type-${where}`;
    types.classList.add("rb-type");
    const operators = select(t("components.rule_builder.operator"), type.operators.map((o) => [o.key, o.label]), condition.operator, (key) => this.#change(model.replaceItem(this.tree, path, expression.withOperator(current, key)), `op-${where}`));
    operators.dataset.rbKey = `op-${where}`;
    operators.classList.add("rb-operator");
    row.append(left, types, operators);
    const right = expression.isUnary(spec, condition) ? null : text("right", t("components.rule_builder.compare_with"), "rb-right", "right");
    if (right) row.append(right);
    row.append(this.#remove(path, t("components.rule_builder.remove_condition")));
    const note = make("div", "rb-hint");
    if (type.hint) note.append(make("span", "", type.hint));
    if (type.insert && right) {
      const chip = make("button", "button button--ghost button--sm rb-insert", type.insert);
      chip.type = "button";
      chip.setAttribute("aria-label", t("components.rule_builder.insert", { text: type.insert }));
      chip.addEventListener("click", () => {
        right.setRangeText(type.insert, right.selectionStart ?? right.value.length, right.selectionEnd ?? right.value.length, "end");
        right.dispatchEvent(new Event("input", { bubbles: true }));
        right.focus();
      });
      note.append(" ", chip);
    }
    note.hidden = !note.childNodes.length;
    const line = make("p", "rb-problem");
    line.id = `${this.id}-problem-${where}`;
    line.hidden = true;
    left.setAttribute("aria-describedby", line.id);
    row.append(note, line);
    this.lines.set(place, { row, line, input: left });
    return row;
  }

  #row(condition, path) {
    if (this.expression) return this.#expressionRow(condition, path);
    const where = path.join("-");
    const field = model.fieldOf(this.schema, condition.field) ?? this.schema.fields[0];
    const row = make("div", "rb-row");
    const fieldSelect = select(t("components.rule_builder.field"), this.schema.fields.map((f) => [f.key, f.label]), field.key, (key) => this.#change(model.replaceItem(this.tree, path, model.withField(this.schema, condition, key)), `field-${where}`));
    fieldSelect.dataset.rbKey = `field-${where}`;
    const operator = select(t("components.rule_builder.operator"), field.operators.map((o) => [o.key, o.label]), condition.op, (op) => this.#change(model.replaceItem(this.tree, path, model.withOperator(condition, op)), `op-${where}`));
    operator.dataset.rbKey = `op-${where}`;
    operator.disabled = field.operators.length === 1;
    const bin = make("button", "icon-button icon-button--sm is-danger");
    bin.type = "button";
    bin.title = t("components.rule_builder.remove_condition");
    bin.setAttribute("aria-label", t("components.rule_builder.remove_condition"));
    bin.append(icon("trash"));
    bin.addEventListener("click", () => this.#change(model.removeItem(this.tree, path)));
    row.append(fieldSelect);
    if (field.prefix) row.append(model.namesLane(field) ? this.#lane(field, condition, path) : this.#name(field, condition, path));
    row.append(operator, this.#value(field, condition, path), bin);
    return row;
  }

  /** The lane of a condition (`lane.<id>`): chosen by title from the board's lanes, stored as its id. A lane that is gone stays, named by its id. */
  #lane(field, condition, path) {
    const id = model.nameOf(field, condition.field);
    const lanes = [...(field.lanes ?? [])];
    const options = [["", t("components.rule_builder.lane_placeholder")], ...lanes.map((lane) => [lane.id, lane.title])];
    if (id && !lanes.some((lane) => lane.id === id)) options.push([id, id]);
    const choice = select(t("components.rule_builder.lane_name"), options, id, (chosen) => {
      this.tree = model.replaceItem(this.tree, path, model.withName(field, model.itemAt(this.tree, path), chosen));
      this.onChange(this.tree);
    });
    choice.classList.add("rb-name");
    return choice;
  }

  /** The name of a result field (`gain` of `var.gain`), typed without drawing again. */
  #name(field, condition, path) {
    const input = Object.assign(make("input", "field__control rb-text rb-name"), { type: "text", value: model.nameOf(field, condition.field), maxLength: 64, autocomplete: "off", spellcheck: false });
    input.setAttribute("aria-label", t("components.rule_builder.result_field_name"));
    input.placeholder = t("components.rule_builder.result_field_placeholder");
    input.addEventListener("input", () => {
      this.tree = model.replaceItem(this.tree, path, model.withName(field, model.itemAt(this.tree, path), input.value.trim()));
      this.onChange(this.tree);
    });
    return input;
  }

  #value(field, condition, path) {
    // typing or ticking changes the tree without drawing again, so the control keeps its focus and caret
    const set = (value) => {
      this.tree = model.replaceItem(this.tree, path, model.withValue(condition, value));
      condition = model.itemAt(this.tree, path);
      this.onChange(this.tree);
    };
    if (field.kind === "choice") {
      const wrap = make("div", "rb-choices");
      wrap.setAttribute("role", "group");
      wrap.setAttribute("aria-label", field.label);
      for (const option of field.options) {
        const label = make("label", "rb-chip");
        const box = Object.assign(make("input", "rb-chip__input"), { type: "checkbox", checked: condition.value.includes(option.value) });
        box.addEventListener("change", () => {
          const chosen = new Set(condition.value);
          if (box.checked) chosen.add(option.value);
          else chosen.delete(option.value);
          set(field.options.map((o) => o.value).filter((v) => chosen.has(v)));
        });
        const tick = make("span", "rb-chip__tick");
        tick.append(icon("check"));
        label.append(box, tick, make("span", "", option.label));
        wrap.append(label);
      }
      return wrap;
    }
    if (field.kind === "duration") {
      const wrap = make("div", "rb-duration");
      const offered = model.durationUnits(field);
      const { amount, unit } = model.splitDuration(condition.value, offered);
      const number = Object.assign(make("input", "field__control rb-number"), { type: "number", min: field.minimum === 0 ? 0 : 1, step: 1, value: String(amount) });
      number.setAttribute("aria-label", t("components.rule_builder.amount"));
      const units = select(t("components.rule_builder.unit"), offered.map((u) => [u, t(`components.rule_builder.units.${u}`)]), unit, () => update());
      const update = () => set(model.joinDuration(Number(number.value) || 0, units.value));
      number.addEventListener("input", update);
      wrap.append(number, units);
      return wrap;
    }
    if (field.kind === "number") {
      const number = Object.assign(make("input", "field__control rb-number"), { type: "number", step: "any", value: String(condition.value) });
      number.setAttribute("aria-label", field.label);
      number.addEventListener("input", () => set(Number(number.value)));
      return number;
    }
    if (field.kind === "count") {
      const number = Object.assign(make("input", "field__control rb-number"), { type: "number", min: 1, step: 1, value: String(condition.value) });
      number.setAttribute("aria-label", field.label);
      number.addEventListener("input", () => set(Math.round(Number(number.value)) || 0));
      return number;
    }
    const input = Object.assign(make("input", "field__control rb-text"), { type: "text", value: condition.value, maxLength: 120, autocomplete: "off", spellcheck: false });
    input.setAttribute("aria-label", field.label);
    input.placeholder = field.placeholder ?? "";
    input.addEventListener("input", () => set(input.value));
    return input;
  }
}
