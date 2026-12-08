/* The details of a mapping line in the Mapping tab (ADR-158): what the line is made of, read only. `detailsOf` is the pure part: for each reference of the line the reference as the editor
 * shows it and where it sits (the node that holds it and the setting). `MappingDetails` is the panel that shows it, pinned next to the line while it is selected. It changes nothing:
 * there is no button that edits or removes a reference, and the panel is only a way of reading what the line stands for; the references stay in the settings of the nodes. */
import { icon } from "../components/icons.js";
import { t, tn } from "../i18n.js";
import { displayText } from "./reference-names.js";

let panels = 0; // the panels of a page are named by it: a page may hold more than one canvas

/**
 * What the details of a line say.
 * @param {{id: string, from: string, to: string, occurrences: {key: string, shown: string}[]}} line a line of `mappingOf`
 * @param {Map<string, object>|object[]} nodes the nodes of the graph
 * @param {{nameOf: (node: object) => string, settingOf: (node: object, key: string) => string}} words how a node and a setting of it are called
 * @returns {{id: string, title: string, rows: {reference: string, node: string, setting: string, where: string}[]}} one row for each occurrence, in the order of the settings
 */
export function detailsOf(line, nodes, { nameOf, settingOf }) {
  const byId = nodes instanceof Map ? nodes : new Map(nodes.map((node) => [node.id, node]));
  const from = byId.get(line.from);
  const to = byId.get(line.to);
  const rows = line.occurrences.map((occurrence) => {
    const setting = to ? settingOf(to, occurrence.key) : occurrence.key;
    const node = to ? nameOf(to) : "";
    return { reference: displayText(occurrence.shown, byId), node, setting, where: t("editor.mapping_lines.where", { node, setting }) };
  });
  return { id: line.id, title: t("editor.view_tabs.line_title", { from: from ? nameOf(from) : "", to: to ? nameOf(to) : "" }), rows };
}

/** What a line is called to a screen reader: from where to where, what is on it and how many references it holds (every reference, not only the different ones). */
export function lineLabel(line, nodes, nameOf) {
  const byId = nodes instanceof Map ? nodes : new Map(nodes.map((node) => [node.id, node]));
  const [from, to] = [byId.get(line.from), byId.get(line.to)];
  return tn("editor.mapping_lines.line_label", line.occurrences.length, { from: from ? nameOf(from) : "", to: to ? nameOf(to) : "", label: line.label });
}

export class MappingDetails {
  /**
   * @param {HTMLElement} viewport the element the panel is placed in (positioned: the panel's coordinates are its own)
   * @param {{onClose: () => void}} options `onClose` is called when the close button or Escape in the panel asks to end the selection
   */
  constructor(viewport, { onClose }) {
    this.viewport = viewport;
    this.id = `ge-mapline-details-${++panels}`;
    this.shown = null; // what the panel holds now, as text: it is drawn again only when it differs, so a screen reader is not told the same twice
    this.element = document.createElement("div");
    this.element.className = "ge-mapline-details";
    this.element.id = this.id;
    this.element.hidden = true;
    this.element.setAttribute("role", "region");
    this.element.setAttribute("aria-live", "polite");
    this.element.setAttribute("aria-label", t("editor.mapping_lines.details"));
    this.element.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      onClose();
    });
    this.onClose = onClose;
    viewport.append(this.element);
  }

  /** Show the details, with the panel's corner at `point` (pixels in the viewport) as far as it fits. */
  show(details, point) {
    const key = JSON.stringify(details);
    if (this.shown !== key) {
      this.shown = key;
      this.element.replaceChildren(this.#head(details), this.#list(details));
    }
    this.element.hidden = false;
    this.place(point);
  }

  /** Put the panel at `point` (pixels in the viewport), kept inside the viewport. */
  place(point) {
    if (this.element.hidden) return;
    const { clientWidth: width, clientHeight: height } = this.viewport;
    const { offsetWidth: w, offsetHeight: h } = this.element;
    this.element.style.left = `${Math.max(4, Math.min(point.x, width - w - 4))}px`;
    this.element.style.top = `${Math.max(4, Math.min(point.y, height - h - 4))}px`;
  }

  hide() {
    this.shown = null;
    this.element.hidden = true;
  }

  get isOpen() {
    return !this.element.hidden;
  }

  #head(details) {
    const head = document.createElement("div");
    head.className = "ge-mapline-details__head";
    const title = document.createElement("strong");
    title.className = "ge-mapline-details__title";
    title.textContent = details.title;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "icon-button icon-button--sm";
    close.setAttribute("aria-label", t("editor.mapping_lines.close_details"));
    close.title = t("editor.mapping_lines.close_details");
    close.append(icon("x"));
    close.addEventListener("click", () => this.onClose());
    head.append(title, close);
    return head;
  }

  #list(details) {
    const list = document.createElement("ul");
    list.className = "ge-mapline-details__list";
    list.setAttribute("aria-label", tn("editor.mapping_lines.references", details.rows.length));
    for (const row of details.rows) {
      const item = document.createElement("li");
      const reference = document.createElement("code");
      reference.className = "ge-mapline-details__ref";
      reference.textContent = row.reference;
      const where = document.createElement("span");
      where.className = "ge-mapline-details__where";
      where.textContent = row.where;
      item.append(reference, where);
      list.append(item);
    }
    return list;
  }
}
