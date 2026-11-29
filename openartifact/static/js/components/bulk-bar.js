/* The bar above a list while rows are selected: how many, "Select all N" when more exist than are shown, clear, and
 * the bulk action. Behaviour only; the markup is the page's ([data-bulk] with [data-bulk-count], [data-bulk-all],
 * [data-bulk-clear], [data-bulk-delete]). Pairs with components/selection.js. */
import { plural } from "../tasks/history-format.js";
import { t } from "../i18n.js";

export class BulkBar {
  /**
   * @param {HTMLElement} root the [data-bulk] element
   * @param {string} noun what the rows are ("execution")
   * @param {{onClear: () => void, onAll: () => void, onDelete: () => void, onRerun?: () => void}} actions `onRerun` is for a page whose
   *   bar has a [data-bulk-rerun] button (ADR-099); the button is on or off through the `rerun` state of render()
   */
  constructor(root, noun, { onClear, onAll, onDelete, onRerun }) {
    this.root = root;
    this.noun = noun;
    this.count = root.querySelector("[data-bulk-count]");
    this.all = root.querySelector("[data-bulk-all]");
    this.rerun = root.querySelector("[data-bulk-rerun]");
    this.all.addEventListener("click", onAll);
    root.querySelector("[data-bulk-clear]").addEventListener("click", onClear);
    root.querySelector("[data-bulk-delete]").addEventListener("click", onDelete);
    if (this.rerun && onRerun) this.rerun.addEventListener("click", () => this.rerun.getAttribute("aria-disabled") !== "true" && onRerun());
  }

  /**
   * @param {number} selected how many are selected
   * @param {{total: number, offerAll: boolean, everything: boolean, busy?: boolean}} state `total`: how many the list
   *   holds in all; `offerAll`: show "Select all N" (all that are shown are selected and more exist than are shown);
   *   `everything`: all of them are selected, not only the shown ones; `rerun`: `{enabled, title}` of the Rerun button (a disabled one
   *   keeps its tooltip, which says why)
   */
  render(selected, { total, offerAll, everything, busy = false, rerun = null }) {
    this.root.hidden = selected === 0;
    this.count.textContent = everything ? t("components.bulk_bar.all_selected", { what: plural(total, this.noun) }) : `${selected} selected`;
    const offer = offerAll && !everything;
    this.all.hidden = !offer;
    if (offer) this.all.textContent = t("components.bulk_bar.select_all", { what: plural(total, this.noun) });
    for (const button of this.root.querySelectorAll("button")) button.disabled = busy;
    if (this.rerun && rerun) {
      this.rerun.setAttribute("aria-disabled", String(!rerun.enabled)); // not `disabled`: it keeps its tooltip
      this.rerun.title = rerun.title ?? "";
    }
  }
}
