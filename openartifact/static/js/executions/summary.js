/* The strip of counters above the list. Each is a toggle button: pressing it applies the filter that
 * shows exactly those executions, pressing it again (or "Total") clears the filters. */
import { Filters } from "./filters.js";
import { assertBuiltins, BUILTIN_SUMMARY, SUMMARY_SLOT } from "./slots.js";

/** The filters each counter stands for. `total` means no filter at all. */
const COUNTERS = {
  running: new Filters({ status: ["running"] }),
  failed_24h: new Filters({ status: ["failed"], range: "24h" }),
  done_24h: new Filters({ status: ["done"], range: "24h" }),
  total: new Filters(),
};

/** The built-in tiles as the factories of the client slot `openartifact.executions.summary`, by the keys of the server's region: each gives the
 * filters a press applies and how to read its number from the summary. */
export const tileFactories = () =>
  assertBuiltins(SUMMARY_SLOT, Object.fromEntries(Object.entries(COUNTERS).map(([key, filters]) => [key, () => ({ filters, value: (summary) => summary[key] })])), BUILTIN_SUMMARY);

const sameFilters = (a, b) => a.toSearch() === b.toSearch();

export class SummaryStrip {
  /**
   * @param {HTMLElement} root the section
   * @param {(filters: Filters) => void} onSelect
   * @param {Object<string, {filters: Filters, value: (summary: object) => *}>} [tiles] the tiles by key: the built-in ones, and the ones
   *   other distributions add (ADR-131, addendum 21)
   */
  constructor(root, onSelect, tiles = Object.fromEntries(Object.entries(COUNTERS).map(([key, filters]) => [key, { filters, value: (summary) => summary[key] }]))) {
    this.root = root;
    this.tiles = tiles;
    this.buttons = [...root.querySelectorAll("[data-summary]")];
    this.current = new Filters();
    for (const button of this.buttons) if (this.tiles[button.dataset.summary]) button.addEventListener("click", () => onSelect(this.#target(button.dataset.summary)));
  }

  #target(key) {
    const target = this.tiles[key].filters;
    const pressed = sameFilters(this.current.with({ pageSize: "" }), target);
    return pressed ? new Filters({ pageSize: this.current.pageSize }) : target.with({ pageSize: this.current.pageSize });
  }

  /** @param {{running: number, failed_24h: number, done_24h: number, total: number}} summary */
  render(summary) {
    for (const button of this.buttons) {
      const tile = this.tiles[button.dataset.summary];
      if (tile) button.querySelector("[data-summary-value]").textContent = String(tile.value(summary));
    }
  }

  /** Mark the counter whose filter is the current one (the total counts when nothing is filtered). */
  setFilters(filters) {
    this.current = filters;
    for (const button of this.buttons) {
      const tile = this.tiles[button.dataset.summary];
      const on = Boolean(tile) && filters.active && sameFilters(filters.with({ pageSize: "" }), tile.filters);
      button.setAttribute("aria-pressed", String(on));
    }
  }
}
