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
 */
import { RuleBuilder } from "./rule-builder.js";
import { emptyGroup } from "./rule-model.js";
import { ColourField, surfaceColour } from "./colour-field.js";
import { Checkbox } from "./checkbox.js";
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
   * @param {{onChange?: (change: {when?: object, action?: string}) => void}} [options]
   */
  constructor(root, schema, { onChange = () => {} } = {}) {
    this.root = root;
    this.schema = schema;
    this.onChange = onChange;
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
    let conditional = !always || Boolean(rule.conditional) || rule.when.items.length > 0;
    const needsCondition = () => Boolean(this.schema.actions.find((a) => a.key === action)?.needsCondition);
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
      const chosen = this.schema.actions.find((a) => a.key === choice.value);
      // an action with settings starts with its defaults; one without has none
      const change = { action: choice.value, params: chosen?.defaults ? { ...chosen.defaults } : undefined };
      this.onChange(chosen?.startsOff ? { ...change, enabled: false } : change);
      action = choice.value;
      if (always && needsCondition() && !conditional) this.onChange({ conditional: true });
      showMode();
      this.#drawParams(params, choice.value, change.params ?? {});
    });
    this.#drawParams(params, rule.action, rule.params ?? {});
    then.append(label, choice, params);

    showMode();
    this.root.replaceChildren(make("p", "rs-rule__label", t("components.rule_set.if")), when, then);
  }

  /** The settings of the chosen action (`action.params`), each a control that says `{params}`: a text, a choice, a colour of one's own
   * (`kind: "colour"`, shown while `showWhen` holds) or the format of a piece of text (`kind: "format"`). */
  #drawParams(box, key, values) {
    const definitions = this.schema.actions.find((a) => a.key === key)?.params ?? [];
    let current = { ...values };
    const wraps = new Map();
    const fields = new Map();
    const say = (name, value) => {
      current = { ...current };
      if (value === undefined) delete current[name];
      else current[name] = value;
      this.onChange({ params: current });
      for (const def of definitions) if (def.showWhen) wraps.get(def.key).hidden = !this.#shows(def, current);
    };
    box.replaceChildren(
      ...definitions.map((def) => {
        const id = `rs-param-${Math.random().toString(36).slice(2, 7)}`;
        const wrap = make("div", def.kind === "format" ? "rs-rule__param rs-rule__param--format" : "rs-rule__param");
        wraps.set(def.key, wrap);
        wrap.hidden = !this.#shows(def, current);
        if (def.kind === "format") {
          wrap.append(this.#formatPart(def, current[def.key] ?? {}, (part) => say(def.key, Object.keys(part).length ? part : undefined)));
          return wrap;
        }
        if (def.kind === "colour") {
          const field = this.#colourField(def, current[def.key] ?? "", (text) => say(def.key, text));
          fields.set(def.key, field);
          wrap.append(field.element);
          return wrap;
        }
        const label = make("label", "rs-rule__label", def.label);
        label.htmlFor = id;
        let control;
        if (def.kind === "text") {
          control = Object.assign(make("input", "field__control rb-text"), { type: "text", maxLength: def.max ?? 24, value: current[def.key] ?? "", autocomplete: "off" });
          control.addEventListener("input", () => say(def.key, control.value));
        } else {
          control = make("select", "field__control rb-select");
          for (const option of def.options) control.append(new Option(option.label, option.value));
          control.value = current[def.key] ?? def.options[0].value;
          control.addEventListener("change", () => {
            if (def.startColour) {
              // choosing the custom tone starts with a colour to change; leaving it drops the colour
              const custom = control.value === def.startColour.when;
              const hex = custom ? current[def.startColour.key] || def.startColour.value : undefined;
              current = { ...current };
              if (hex) current[def.startColour.key] = hex;
              else delete current[def.startColour.key];
              fields.get(def.startColour.key)?.setValue(hex ?? "");
            }
            say(def.key, control.value);
          });
        }
        control.id = id;
        wrap.append(label, control);
        return wrap;
      }),
    );
  }

  #shows(def, current) {
    return !def.showWhen || Object.entries(def.showWhen).every(([name, value]) => current[name] === value);
  }

  /** A colour field whose hint compares the colour with the surface the rule's card stands on. */
  #colourField(def, value, onChange) {
    return new ColourField({
      value,
      label: def.label,
      hint: def.hint ?? "",
      onChange,
      against: def.checkContrast ? () => surfaceColour(this.root) : null,
    });
  }

  /** The format of the title or the body: a colour (unchanged, a tone or one's own) and the effects, as `{tone?, hex?, bold?, …}` (what is off is left out). */
  #formatPart(def, value, onPart) {
    let part = { ...value };
    const send = () => onPart({ ...part });
    const group = make("fieldset", "fmt__part");
    group.dataset.formatPart = def.key;
    group.append(make("legend", "fmt__title", def.label));
    const label = make("label", "rs-rule__label", def.colourLabel);
    const select = make("select", "field__control rb-select");
    for (const option of def.colours) select.append(new Option(option.label, option.value));
    select.value = part.tone ?? "";
    label.append(select);
    const own = this.#colourField({ label: def.hexLabel, hint: def.hint, checkContrast: true }, part.hex ?? "", (text) => {
      part = { ...part, hex: text };
      send();
    });
    own.element.hidden = part.tone !== "custom";
    select.addEventListener("change", () => {
      const { tone, hex, ...rest } = part;
      part = select.value ? { ...rest, tone: select.value } : rest;
      if (select.value === "custom") {
        part.hex = hex || "#2E7D32";
        own.setValue(part.hex);
      }
      own.element.hidden = select.value !== "custom";
      send();
    });
    const effects = make("div", "fmt__effects");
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
    group.append(label, own.element, effects);
    return group;
  }
}
