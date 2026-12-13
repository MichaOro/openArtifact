/* The small window of watching a card (regions/board/window_watch.html): the types a person is told about, as checkboxes in two columns, and what
 * can be done with them: watch (or change the types), or stop watching. It only collects and asks; the card's own code decides what the answer
 * changes (tasks/card-watch.js). The checkboxes are the shared piece `WatchTypes` (watch-types.js), which the popover of the board card's watch
 * icon shows as well.
 *
 *   dialog.open({ number, watch: {watching, types, available, default}, onSave(types) -> Promise, onStop() -> Promise }) */
import { t } from "../i18n.js";
import { ActionDialog } from "./action-dialog.js";
import { WatchTypes } from "./watch-types.js";

export class WatchDialog extends ActionDialog {
  /** @param {import("./modal.js").Modal} modal rendered by regions/board/window_watch.html */
  constructor(modal) {
    super(modal, t("watch.failed"));
    this.form = this.root.querySelector("form");
    this.types = new WatchTypes(this.root.querySelector("[data-watch-types]"), { onChange: () => this.#sync() });
    this.stopButton = this.root.querySelector("[data-watch-stop]");
    this.submitLabel = this.submitButton.querySelector("[data-submit-label]");
    this.onSave = null;
    this.onStop = null;
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.#save();
    });
    this.stopButton.addEventListener("click", () => this.#stop());
  }

  /** @param {{number: number, watch: object, onSave: (types: string[]) => Promise<unknown>, onStop: () => Promise<unknown>}} options */
  open({ number, watch, onSave, onStop }) {
    this.onSave = onSave;
    this.onStop = onStop;
    this.titleEl.textContent = t("watch.title", { number });
    this.submitLabel.textContent = watch.watching ? t("common.save") : t("watch.start");
    this.stopButton.hidden = !watch.watching;
    this.types.fill(watch);
    this.setError("");
    this.#sync();
    this.modal.open();
    this.types.first?.focus();
  }

  #sync() {
    const ok = this.types.valid;
    this.submitButton.disabled = !ok;
    this.setError(ok ? "" : t("watch.choose_one"));
  }

  async #save() {
    const types = this.types.chosen;
    if (this.busy || !this.types.valid) return;
    await this.run(() => this.onSave(types));
  }

  async #stop() {
    if (this.busy) return;
    await this.run(() => this.onStop());
  }
}
