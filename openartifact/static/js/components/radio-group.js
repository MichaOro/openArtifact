/* A group of radio buttons: one choice of a few, all visible at once (the *Add / Remove / Keep* of a label in a lane's *Labels* action, ADR-071
 * addendum 8). An element with `role="radiogroup"` named by its legend, so a screen reader names the group; the native `<input type="radio">` stays inside its label, so the arrow
 * keys, Space and the `change` event work as they do natively. The look (token colours, size, spacing) is the component's, never the place's.
 *
 *   const group = new RadioGroup({ legend: "Shipped", options: [{ value: "add", label: "Add" }, ...], value: "keep", onChange: (value) => ... });
 *   parent.append(group.element);   group.value   group.value = "add"   group.inputs  (the native inputs, by their `value`)
 *   new RadioGroup({ ..., inline: true })   the legend stands left of the options in one row (a row of a table of choices); else it stands above
 */

let counter = 0;

export class RadioGroup {
  /**
   * @param {{legend: string, options: {value: string, label: string}[], value?: string, inline?: boolean, onChange?: (value: string) => void}} options
   */
  constructor({ legend, options, value = options[0]?.value ?? "", inline = false, onChange = null }) {
    counter += 1;
    const name = `radio-group-${counter}`;
    this.element = document.createElement("div");
    this.element.className = `rg${inline ? " rg--inline" : ""}`;
    this.element.setAttribute("role", "radiogroup");
    const title = document.createElement("span");
    title.id = `${name}-legend`;
    this.element.setAttribute("aria-labelledby", title.id);
    title.className = "rg__legend";
    title.textContent = legend;
    const choices = document.createElement("div");
    choices.className = "rg__options";
    /** @type {Map<string, HTMLInputElement>} */
    this.inputs = new Map();
    for (const option of options) {
      const label = document.createElement("label");
      label.className = "rg__option";
      const input = document.createElement("input");
      input.type = "radio";
      input.name = name;
      input.value = option.value;
      input.className = "rg__input";
      input.checked = option.value === value;
      input.addEventListener("change", () => {
        if (input.checked) onChange?.(option.value);
      });
      const text = document.createElement("span");
      text.textContent = option.label;
      label.append(input, text);
      choices.append(label);
      this.inputs.set(option.value, input);
    }
    this.element.append(title, choices);
  }

  get value() {
    return [...this.inputs.values()].find((i) => i.checked)?.value ?? "";
  }

  set value(value) {
    for (const [key, input] of this.inputs) input.checked = key === value;
  }
}
