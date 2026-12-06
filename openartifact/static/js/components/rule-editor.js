/* One rule, "if <conditions> then <action>": a rule builder for the conditions and a choice of what to do. Which fields
 * and actions exist is the schema's (rule-model.js), so retention of executions, guards and, later, lanes use the same
 * component. The editor holds no list and no state of its own: it draws the rule it is given and says what the user
 * changed (`{when}` or `{action}`); the list around it (rule-list.js) and the page decide what that means.
 *
 *   const editor = new RuleEditor(element, schema, { onChange: (change) => ... });  editor.load(rule);
 *
 * A schema with `always: {label}` (the card rules, ADR-071) opts in to a choice above the conditions: "Always" (no condition,
 * the rule holds for every card of its place) or "Only when…" (the conditions follow). That choice is `rule.conditional`,
 * a flag of the open dialog and never saved: a rule with conditions is "only when", one without is "always" unless the
 * user chose "only when" and has not yet named a condition (the page keeps Save off until it does). An action with
 * `needsCondition` (delete) cannot be "always". Other schemas (executions' retention, guards) have no such choice:
 * there an empty rule does nothing.
 *
 * A schema with `multipleActions` (the card rules) gives a rule one to `maxActions` actions, `rule.actions = [{action, params}]`: the "Then" block is
 * a list of rows (an action with its settings, the arrows that move it, a bin), and "Then +" adds one; an action that has `once` may be in
 * one row only (the choice of the others leaves it out). The editor then says `{actions}` (the whole list) in place of `{action, params}`. Without
 * the option (guards: `multipleActions: false` in the options, default what the schema says) the block is the one choice it was.
 */
import { RuleBuilder } from "./rule-builder.js";
import { actionsOf, emptyGroup } from "./rule-model.js";
import { ColourField, surfaceColour } from "./colour-field.js";
import { Checkbox } from "./checkbox.js";
import { Combobox } from "./combobox.js";
import { RadioGroup } from "./radio-group.js";
import { moveButtons } from "./move-buttons.js";
import { icon } from "./icons.js";
import { t } from "../i18n.js";

function make(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

export class RuleEditor {
  /**
   * @param {HTMLElement} root
   * @param {{fields: object[], actions: {key: string, label: string}[]}} schema
   * @param {{onChange?: (change: object) => void, multipleActions?: boolean}} [options] `multipleActions`: one to `schema.maxActions` actions in a
   *   rule (default: what the schema says, which is off for guards)
   */
  constructor(root, schema, { onChange = () => {}, multipleActions = Boolean(schema.multipleActions) } = {}) {
    this.root = root;
    this.schema = schema;
    this.onChange = onChange;
    this.multiple = multipleActions;
    root.classList.add("rs-rule");
  }

  /** @param {{when: object, action: string}} rule */
  load(rule) {
    const when = make("div", "rs-rule__when");
    const builderBox = make("div", "rs-rule__conditions");
    const builder = new RuleBuilder(builderBox, this.schema, { onChange: (tree) => this.onChange({ when: tree }) });
    builder.load(rule.when);
    when.append(builderBox);
    const always = this.schema.always;
    let mode = null;
    let action = rule.action;
    let actions = this.multiple ? actionsOf(rule).map((a) => ({ action: a.action, params: { ...(a.params ?? {}) } })) : [];
    let conditional = !always || Boolean(rule.conditional) || rule.when.items.length > 0;
    const kinds = () => (this.multiple ? actions.map((a) => a.action) : [action]);
    const needsCondition = () => kinds().some((key) => this.schema.actions.find((a) => a.key === key)?.needsCondition);
    const showMode = () => {
      if (!always) return;
      if (needsCondition()) conditional = true;
      mode.value = conditional ? "when" : "always";
      mode.options[0].disabled = needsCondition();
      builderBox.hidden = !conditional;
    };
    if (always) {
      mode = make("select", "field__control rb-select rs-rule__mode");
      mode.setAttribute("aria-label", t("components.rule_set.condition_mode"));
      mode.append(new Option(always.label, "always"), new Option(t("components.rule_set.only_when"), "when"));
      mode.addEventListener("change", () => {
        conditional = mode.value === "when";
        if (conditional) this.onChange({ conditional: true });
        else {
          builder.load(emptyGroup());
          this.onChange({ when: emptyGroup(), conditional: false });
        }
        showMode();
      });
      when.prepend(mode);
    }

    const then = this.multiple
      ? this.#thenList(actions, (list, extra = {}) => {
          actions = list;
          this.onChange({ actions: list.map((a) => ({ action: a.action, params: { ...a.params } })), ...extra });
          if (always && needsCondition() && !conditional) this.onChange({ conditional: true });
          showMode();
        })
      : this.#thenOne(rule, (key) => {
          action = key;
          if (always && needsCondition() && !conditional) this.onChange({ conditional: true });
          showMode();
        });

    showMode();
    this.root.replaceChildren(make("p", "rs-rule__label", t("components.rule_set.if")), when, then);
  }

  /** The "Then" of a rule with one action (retention, guards): the label, the choice and the settings of the chosen action. */
  #thenOne(rule, chosen) {
    const then = make("div", "rs-rule__then");
    const label = make("label", "rs-rule__label", t("components.rule_set.then"));
    const choice = make("select", "field__control rb-select");
    choice.id = `rs-action-${Math.random().toString(36).slice(2, 7)}`;
    label.htmlFor = choice.id;
    // an action that is `legacy` (card rules: *Set card as done*, replaced by Format) is shown only on the rule that has it
    for (const action of this.schema.actions) if (!action.legacy || action.key === rule.action) choice.append(new Option(action.label, action.key));
    choice.value = rule.action;
    const params = make("div", "rs-rule__params");
    choice.addEventListener("change", () => {
      const picked = this.schema.actions.find((a) => a.key === choice.value);
      // an action with settings starts with its defaults; one without has none
      const change = { action: choice.value, params: picked?.defaults ? { ...picked.defaults } : undefined };
      this.onChange(picked?.startsOff ? { ...change, enabled: false } : change);
      chosen(choice.value);
      this.#drawParams(params, choice.value, change.params ?? {}, (current) => this.onChange({ params: current }));
    });
    this.#drawParams(params, rule.action, rule.params ?? {}, (current) => this.onChange({ params: current }));
    then.append(label, choice, params);
    return then;
  }

  /** The "Then" of a rule with several actions: a row for each (its choice and settings, the arrows, the bin) and the button that adds one.
   * `apply(list, extra)` is told the whole list whenever it changed; the rows are drawn again when their number or order changed. */
  #thenList(start, apply) {
    const max = this.schema.maxActions ?? 6;
    let list = start;
    const then = make("div", "rs-rule__then rs-rule__then--list");
    const rows = make("div", "rs-rule__actions");
    const add = make("button", "button button--ghost button--sm rs-rule__add");
    add.type = "button";
    add.dataset.addAction = "";
    add.setAttribute("aria-label", t("components.rule_set.add_action"));
    add.append(icon("plus"), document.createTextNode(t("components.rule_set.then")));
    const free = (except = -1) => {
      const used = new Set(list.filter((_, i) => i !== except).map((a) => a.action));
      return this.schema.actions.filter((a) => !a.legacy && !(a.once && used.has(a.key)));
    };
    const commit = (next, extra) => {
      list = next;
      apply(list, extra);
    };
    const draw = () => {
      rows.replaceChildren(...list.map((item, index) => row(item, index)));
      add.hidden = list.length >= max;
    };
    const row = (item, index) => {
      const wrap = make("div", "rs-rule__action");
      wrap.dataset.actionRow = String(index);
      const head = make("div", "rs-rule__action-head");
      const choice = make("select", "field__control rb-select");
      choice.setAttribute("aria-label", t("components.rule_set.action_number", { number: index + 1 }));
      const keys = new Set(free(index).map((a) => a.key));
      for (const spec of this.schema.actions) if (keys.has(spec.key) || spec.key === item.action) choice.append(new Option(spec.label, spec.key));
      choice.value = item.action;
      const spec = this.schema.actions.find((a) => a.key === item.action);
      if (spec?.help) choice.title = spec.help; // an action that needs an explanation has it as the tooltip of its choice
      const tools = make("div", "rs-rule__action-tools");
      const buttons = moveButtons({
        name: spec?.label ?? item.action,
        index,
        last: list.length - 1,
        onMove: (step) => {
          const next = [...list];
          [next[index], next[index + step]] = [next[index + step], next[index]];
          commit(next);
          draw();
        },
      });
      const bin = make("button", "icon-button icon-button--sm is-danger");
      bin.type = "button";
      bin.dataset.removeAction = "";
      bin.disabled = list.length <= 1;
      bin.title = bin.ariaLabel = t("components.rule_set.remove_action", { number: index + 1 });
      bin.append(icon("trash"));
      bin.addEventListener("click", () => {
        commit(list.filter((_, i) => i !== index));
        draw();
      });
      tools.append(buttons.up, buttons.down, bin);
      const params = make("div", "rs-rule__params");
      choice.addEventListener("change", () => {
        const picked = this.schema.actions.find((a) => a.key === choice.value);
        choice.title = picked?.help ?? "";
        const next = list.map((a, i) => (i === index ? { action: choice.value, params: picked?.defaults ? { ...picked.defaults } : {} } : a));
        commit(next, picked?.startsOff ? { enabled: false } : {});
        buttons.up.setAttribute("aria-label", t("common.move_up", { name: picked?.label ?? choice.value }));
        buttons.down.setAttribute("aria-label", t("common.move_down", { name: picked?.label ?? choice.value }));
        draw();
      });
      this.#drawParams(params, item.action, item.params ?? {}, (current) => {
        list = list.map((a, i) => (i === index ? { ...a, params: current } : a));
        apply(list);
      });
      head.append(choice, tools);
      wrap.append(head, params);
      return wrap;
    };
    add.addEventListener("click", () => {
      const spec = free()[0];
      if (!spec || list.length >= max) return;
      commit([...list, { action: spec.key, params: spec.defaults ? { ...spec.defaults } : {} }]);
      draw();
    });
    draw();
    then.append(make("p", "rs-rule__label", t("components.rule_set.then")), rows, add);
    return then;
  }

  /** The settings of the chosen action (`action.params`), each a control that says `{params}`: a text, a choice, a colour of one's own
   * (`kind: "colour"`, shown while `showWhen` holds), the format of a piece of text (`kind: "format"`), a choice of a few shown at once (`kind: "radio"`), a table of labels each with Add / Remove / Keep (`kind: "label-effects"`) or
   * a text with the texts of other rules as suggestions (`kind: "suggest"`). `onParams` hears the whole settings object after every change. */
  #drawParams(box, key, values, onParams) {
    const definitions = this.schema.actions.find((a) => a.key === key)?.params ?? [];
    let current = { ...values };
    const wraps = new Map();
    const fields = new Map();
    const say = (name, value) => {
      current = { ...current };
      if (value === undefined) delete current[name];
      else current[name] = value;
      onParams(current);
      for (const def of definitions) if (def.showWhen) wraps.get(def.key).hidden = !this.#shows(def, current);
    };
    box.replaceChildren(
      ...definitions.map((def) => {
        const id = `rs-param-${Math.random().toString(36).slice(2, 7)}`;
        const wrap = make("div", ["format", "label-effects"].includes(def.kind) ? "rs-rule__param rs-rule__param--format" : "rs-rule__param"); // a section (format, choices) takes the whole row
        wraps.set(def.key, wrap);
        wrap.hidden = !this.#shows(def, current);
        if (def.kind === "format") {
          wrap.append(this.#formatPart(def, current[def.key] ?? {}, (part) => say(def.key, Object.keys(part).length ? part : undefined)));
          return wrap;
        }
        if (def.kind === "label-effects") {
          wrap.append(this.#labelEffects(def, current[def.key] ?? {}, (map) => say(def.key, map)));
          return wrap;
        }
        if (def.kind === "radio") {
          const group = new RadioGroup({ legend: def.label, options: def.options, value: current[def.key] ?? def.options[0].value, onChange: (value) => say(def.key, value) });
          group.element.dataset.radio = def.key;
          wrap.append(group.element);
          return wrap;
        }
        if (def.kind === "suggest") {
          const label = make("label", "rs-rule__label", def.label);
          label.htmlFor = id;
          const host = make("div", "rs-rule__suggest");
          const combo = new Combobox(host, { label: def.label, options: (def.suggestions?.() ?? []).map((text) => ({ value: text, label: text })), freeText: true });
          combo.input.id = id;
          combo.input.maxLength = def.max ?? 24;
          combo.setText(current[def.key] ?? "");
          combo.input.dataset.suggest = def.key;
          combo.input.addEventListener("input", () => say(def.key, combo.input.value));
          combo.onChange = (option) => option && say(def.key, option.value);
          wrap.append(label, host);
          return wrap;
        }
        if (def.kind === "colour") {
          const field = this.#colourField(def, current[def.key] ?? "", (text) => say(def.key, text));
          fields.set(def.key, field);
          wrap.append(field.element);
          return wrap;
        }
        if (def.kind === "text") {
          const label = make("label", "rs-rule__label", def.label);
          label.htmlFor = id;
          const control = Object.assign(make("input", "field__control rb-text"), { type: "text", maxLength: def.max ?? 24, value: current[def.key] ?? "", autocomplete: "off" });
          control.addEventListener("input", () => say(def.key, control.value));
          control.id = id;
          wrap.append(label, control);
          return wrap;
        }
        const row = this.#choiceRow(def.label, def.options, current[def.key] ?? def.options[0].value);
        row.control.addEventListener("change", () => {
          if (def.startColour) {
            // choosing the custom tone starts with a colour to change; leaving it drops the colour
            const custom = row.control.value === def.startColour.when;
            const hex = custom ? current[def.startColour.key] || def.startColour.value : undefined;
            current = { ...current };
            if (hex) current[def.startColour.key] = hex;
            else delete current[def.startColour.key];
            fields.get(def.startColour.key)?.setValue(hex ?? "");
          }
          say(def.key, row.control.value);
        });
        wraps.set(def.key, row.wrap);
        row.wrap.hidden = !this.#shows(def, current);
        return row.wrap;
      }),
    );
  }

  /** A setting that is a choice: the label above the select, in the one row of the dialog's settings (`.rs-rule__param`: the same spacing and
   * width for every choice of every action, the colouring's tone and mode as well as the colour of a piece of text in the Format action). */
  #choiceRow(labelText, options, value) {
    const id = `rs-param-${Math.random().toString(36).slice(2, 7)}`;
    const wrap = make("div", "rs-rule__param");
    const label = make("label", "rs-rule__label", labelText);
    label.htmlFor = id;
    const control = make("select", "field__control rb-select");
    control.id = id;
    for (const option of options) control.append(new Option(option.label, option.value));
    control.value = value;
    wrap.append(label, control);
    return { wrap, control };
  }

  /** The *Labels* action's table: a row for every label that is defined, with a radio group Add / Remove / Keep (default Keep), as `{label id:
   * "add" | "remove"}` (a label that is kept is left out of the map). The rows are a section of the form view; nothing defined says so. */
  #labelEffects(def, value, onMap) {
    const group = make("fieldset", "fv-section");
    group.dataset.labelEffects = def.key;
    group.append(make("legend", "fv-section__title", def.label));
    if (!def.options.length) {
      group.append(make("p", "rb-empty", def.empty ?? ""));
      return group;
    }
    let map = { ...value };
    for (const option of def.options) {
      const choice = new RadioGroup({
        legend: option.label,
        options: def.effects,
        value: map[option.value] ?? "keep",
        inline: true,
        onChange: (effect) => {
          const { [option.value]: _, ...rest } = map;
          map = effect === "keep" ? rest : { ...rest, [option.value]: effect };
          onMap(map);
        },
      });
      choice.element.dataset.labelRow = option.value;
      group.append(choice.element);
    }
    return group;
  }

  #shows(def, current) {
    return !def.showWhen || Object.entries(def.showWhen).every(([name, value]) => current[name] === value);
  }

  /** A colour field whose hint compares the colour with the surface the rule's card stands on. */
  #colourField(def, value, onChange) {
    return new ColourField({
      value,
      label: def.label,
      labelClass: "rs-rule__label", // the label look of this dialog's settings
      hint: def.hint ?? "",
      onChange,
      against: def.checkContrast ? () => surfaceColour(this.root) : null,
    });
  }

  /** The format of the title or the body: a section of the form view (`.fv-section` with its legend; the two sections stand one under the other) with
   * the colour (unchanged, a tone or one's own: the same choice row and the same colour field as the colouring action) and the four effects (the
   * shared Checkbox in a row of the dialog's settings), as `{tone?, hex?, bold?, …}` (what is off is left out). */
  #formatPart(def, value, onPart) {
    let part = { ...value };
    const send = () => onPart({ ...part });
    const group = make("fieldset", "fv-section");
    group.dataset.formatPart = def.key;
    group.append(make("legend", "fv-section__title", def.label));
    const row = this.#choiceRow(def.colourLabel, def.colours, part.tone ?? "");
    const select = row.control;
    const own = this.#colourField({ label: def.hexLabel, hint: def.hint, checkContrast: true }, part.hex ?? "", (text) => {
      part = { ...part, hex: text };
      send();
    });
    const ownRow = make("div", "rs-rule__param");
    ownRow.append(own.element);
    ownRow.hidden = part.tone !== "custom";
    select.addEventListener("change", () => {
      const { tone, hex, ...rest } = part;
      part = select.value ? { ...rest, tone: select.value } : rest;
      if (select.value === "custom") {
        part.hex = hex || "#2E7D32";
        own.setValue(part.hex);
      }
      ownRow.hidden = select.value !== "custom";
      send();
    });
    const effects = make("div", "rs-rule__params rs-rule__params--group");
    for (const effect of def.effects) {
      const box = new Checkbox({
        label: effect.label,
        checked: Boolean(part[effect.key]),
        size: "md",
        onChange: (on) => {
          const { [effect.key]: _, ...rest } = part;
          part = on ? { ...rest, [effect.key]: true } : rest;
          send();
        },
      });
      box.input.dataset.effect = effect.key;
      effects.append(box.element);
    }
    group.append(row.wrap, ownRow, effects);
    return group;
  }
}
