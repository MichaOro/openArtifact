/* The small popover of the watch icon on a card of the board (ADR-149 addendum 1): the same choices as the window of the card dialog (the shared
 * checkboxes of watch-types.js), Save and Stop watching, next to the icon instead of a window over the page. It only collects and asks; what an
 * answer changes is the caller's (tasks/main.js). One popover at a time, placed by placePopover (popover.js) under the icon, or above it when
 * there is no room below; a click elsewhere, Escape, a resize or a scroll of the page close it and the focus goes back to the icon (or to the
 * card when the icon went with Stop watching).
 *
 *   popover.toggle(trigger, { number, watch, onSave(types) -> Promise, onStop() -> Promise, back: element for the focus when the trigger is gone }) */
import { t } from "../i18n.js";
import { placePopover } from "./popover.js";
import { WatchTypes } from "./watch-types.js";

const make = (tag, className = "", text = null) => {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
};

export class WatchPopover {
  constructor() {
    this.el = make("div", "popover watch-popover");
    this.el.setAttribute("role", "dialog");
    this.el.dataset.watchPopover = "";
    this.el.hidden = true;
    this.caption = make("p", "popover__caption");
    this.caption.id = "watch-popover-title";
    this.el.setAttribute("aria-labelledby", this.caption.id);
    const fieldset = make("fieldset", "watch-types");
    fieldset.dataset.watchTypes = "";
    fieldset.append(make("legend", "visually-hidden", t("watch.types")));
    this.types = new WatchTypes(fieldset, { onChange: () => this.#sync() });
    this.error = make("p", "form-error");
    this.error.setAttribute("role", "alert");
    this.error.dataset.formError = "";
    this.error.hidden = true;
    this.stopButton = make("button", "button button--ghost button--sm is-danger", t("watch.stop"));
    this.stopButton.type = "button";
    this.stopButton.dataset.watchStop = "";
    this.saveButton = make("button", "button button--primary button--sm", t("common.save"));
    this.saveButton.type = "button";
    this.saveButton.dataset.watchSave = "";
    const actions = make("div", "watch-popover__actions");
    actions.append(this.stopButton, this.saveButton);
    this.el.append(this.caption, fieldset, this.error, actions);

    this.trigger = null;
    this.back = null;
    this.what = null;
    this.busy = false;
    this.stopButton.addEventListener("click", () => this.#run(() => this.what.onStop()));
    this.saveButton.addEventListener("click", () => {
      if (this.types.valid) this.#run(() => this.what.onSave(this.types.chosen));
    });
    this.el.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation(); // the page's own Escape (a dialog, the search) is not meant
      this.close();
    });
    document.addEventListener(
      "pointerdown",
      (event) => {
        if (this.isOpen && !this.el.contains(event.target) && !this.trigger?.contains(event.target)) this.close({ restoreFocus: false });
      },
      true,
    );
    window.addEventListener("resize", () => this.close({ restoreFocus: false }));
    document.addEventListener(
      "scroll",
      (event) => {
        if (this.isOpen && !this.el.contains(event.target)) this.close({ restoreFocus: false }); // the card moved away from it
      },
      true,
    );
  }

  get isOpen() {
    return !this.el.hidden;
  }

  /**
   * Open under `trigger`, or close when it is open for that trigger.
   * @param {HTMLElement} trigger
   * @param {{number: number, watch: object, onSave: (types: string[]) => Promise<unknown>, onStop: () => Promise<unknown>, back?: HTMLElement|null}} what
   */
  toggle(trigger, what) {
    if (this.isOpen && this.trigger === trigger) {
      this.close();
      return;
    }
    this.close({ restoreFocus: false });
    this.trigger = trigger;
    this.back = what.back ?? null;
    this.what = what;
    if (!this.el.isConnected) document.body.append(this.el);
    this.caption.textContent = t("watch.title", { number: what.number });
    this.saveButton.textContent = what.watch.watching ? t("common.save") : t("watch.start");
    this.stopButton.hidden = !what.watch.watching;
    this.types.fill(what.watch);
    this.#setError("");
    this.#sync();
    this.el.hidden = false;
    this.#place();
    trigger.setAttribute("aria-expanded", "true");
    (this.types.first ?? this.saveButton).focus({ preventScroll: true });
  }

  close({ restoreFocus = true } = {}) {
    if (!this.isOpen || this.busy) return;
    this.el.hidden = true;
    this.trigger?.setAttribute("aria-expanded", "false");
    if (!restoreFocus) return;
    const target = this.trigger?.isConnected && !this.trigger.closest("[hidden]") ? this.trigger : this.back;
    target?.focus({ preventScroll: true });
  }

  #place() {
    const rect = this.trigger.getBoundingClientRect();
    placePopover(this.el, (size) => ({ left: rect.right - size.width, top: rect.bottom + 6, flipTop: rect.top - size.height - 6 }));
  }

  #sync() {
    const ok = this.types.valid;
    this.saveButton.disabled = !ok;
    this.#setError(ok ? "" : t("watch.choose_one"));
  }

  #setError(message) {
    this.error.textContent = message;
    this.error.hidden = !message;
  }

  /** Run a request with the buttons blocked; on success the popover closes, a failure is shown in it. */
  async #run(request) {
    if (this.busy) return;
    this.busy = true;
    this.#setError("");
    for (const button of [this.stopButton, this.saveButton]) button.setAttribute("aria-disabled", "true");
    this.el.setAttribute("aria-busy", "true");
    let failed = null;
    try {
      await request();
    } catch (error) {
      failed = error;
    } finally {
      this.busy = false;
      for (const button of [this.stopButton, this.saveButton]) button.removeAttribute("aria-disabled");
      this.el.setAttribute("aria-busy", "false");
    }
    if (failed) this.#setError(failed.detail ?? (failed.message || t("watch.failed")));
    else this.close();
  }
}
