/* The two views of an action in the header of its editor: Definition (the nodes and their connections, as it always was) and Mapping (the references between the nodes as lines,
 * ADR-152). The tabs are the shared `Tabs` (tablist / tab / tabpanel, the arrow keys, Home and End); the canvas is the panel of both. The view is the editor's state of the
 * moment and nothing more: it is not stored anywhere (no storage, no address), so the editor opens on Definition every time. A change of the view is said politely to a screen reader. */
import { Tabs } from "../components/tabs.js";
import { t, tn } from "../i18n.js";

export const DEFINITION = "definition";
export const MAPPING = "mapping";

/** What a screen reader hears when the view changes: which view it is and, for Mapping, how many lines there are. */
export function announcementOf(view, lines) {
  return view === MAPPING ? tn("editor.view_tabs.announce_mapping", lines) : t("editor.view_tabs.announce_definition");
}

export class ViewTabs {
  /**
   * @param {HTMLElement} list the element with role=tablist (`[data-view-tabs]`)
   * @param {{panel: HTMLElement, status: HTMLElement|null, lines: () => number, onChange: (view: string) => void}} options
   *   `panel` the tabpanel (its `aria-labelledby` follows the tab), `status` the live region, `lines` how many lines Mapping draws, `onChange` called with the view chosen
   */
  constructor(list, { panel, status, lines, onChange }) {
    this.panel = panel;
    this.status = status;
    this.lines = lines;
    this.onChange = onChange;
    this.tabs = new Tabs(list, (view) => this.#changed(view));
  }

  /** The view shown now. */
  get view() {
    return this.tabs.selected;
  }

  #changed(view) {
    this.panel.setAttribute("aria-labelledby", `ge-view-${view}`);
    this.onChange(view);
    if (this.status) this.status.textContent = announcementOf(view, this.lines());
  }
}
