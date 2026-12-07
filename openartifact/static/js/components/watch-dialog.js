/* The small window of watching a card (regions/board/window_watch.html): the types a person is told about, as checkboxes in two columns, and what
 * can be done with them: watch (or change the types), or stop watching. It only collects and asks; the card's own code decides what the answer
 * changes (tasks/card-watch.js).
 *
 *   dialog.open({ number, watch: {watching, types, available, default}, onSave(types) -> Promise, onStop() -> Promise }) */
import { t } from "../i18n.js";
import { ActionDialog } from "./action-dialog.js";
import { Checkbox } from "./checkbox.js";
import { canSave, initialTypes, labelKey, orderedTypes } from "./watch-model.js";

export class WatchDialog extends ActionDialog {
  /** @param {import("./modal.js").Modal} modal rendered by regions/board/window_watch.html */
  constructor(modal) {
    super(modal, t("watch.failed"));
    this.form = this.root.querySelector("form");
    this.types = this.root.querySelector("[data-watch-types]");
    this.stopButton = this.root.querySelector("[data-watch-stop]");
    this.submitLabel = this.submitButton.querySelector("[data-submit-label]");
    this.available = [];
    this.boxes = new Map();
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
    this.available = watch.available ?? [];
    const chosen = initialTypes(watch);
    this.titleEl.textContent = t("watch.title", { number });
    this.submitLabel.textContent = watch.watching ? t("common.save") : t("watch.start");
    this.stopButton.hidden = !watch.watching;
    this.boxes.clear();
    this.types.replaceChildren(
      ...this.available.map((type) => {
        const box = new Checkbox({ label: t(labelKey(type)), checked: chosen.has(type), name: type, onChange: () => this.#sync() });
        box.element.dataset.watchType = type;
        this.boxes.set(type, box);
        return box.element;
      }),
    );
    this.setError("");
    this.#sync();
    this.modal.open();
    this.boxes.values().next().value?.input.focus();
  }

  #chosen() {
    return orderedTypes([...this.boxes].filter(([, box]) => box.input.checked).map(([type]) => type), this.available);
  }

  #sync() {
    const ok = canSave(this.#chosen());
    this.submitButton.disabled = !ok;
    this.setError(ok ? "" : t("watch.choose_one"));
  }

  async #save() {
    const types = this.#chosen();
    if (this.busy || !canSave(types)) return;
    await this.run(() => this.onSave(types));
  }

  async #stop() {
    if (this.busy) return;
    await this.run(() => this.onStop());
  }
}
