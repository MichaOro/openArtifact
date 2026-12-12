/* Watching the card that is shown (ADR-149): the rail's entry "Watch card" and the small window of the types. The entry is a toggle: pressed
 * while the acting person watches the card, and a click opens the window either way (to watch, to change the types or to stop). What the
 * server then does with a watched card (a box, what is kept while no page is open) is not here. What the server answers is also told to `onChange`,
 * so the watch icon of the card on the board follows at once (ADR-149 addendum 1). */
import { t } from "../i18n.js";
import { railView } from "../components/watch-model.js";
import { WatchDialog } from "../components/watch-dialog.js";
import { deleteWatch, getWatch, putWatch } from "./watch-api.js";

export class CardWatch {
  /**
   * @param {object} options
   * @param {HTMLElement} options.rail the card's rail (`#card-nav`)
   * @param {import("../components/modal.js").Modal|null} options.modal the window of the types (null: the page has none)
   * @param {() => ({id: string, number: number} | null)} options.current the saved card shown, or null
   * @param {(message: string) => void} options.announce tells a screen reader what was done
   * @param {(message: string) => void} options.fail shows why something did not work
   * @param {(id: string, watching: boolean) => void} [options.onChange] told whether a card is watched, each time the server says it
   */
  constructor({ rail, modal, current, announce, fail, onChange = () => {} }) {
    this.entry = rail.querySelector('[data-card-action="watch"]');
    this.dialog = modal ? new WatchDialog(modal) : null;
    this.current = current;
    this.announce = announce;
    this.fail = fail;
    this.onChange = onChange;
    /** What the server answered for the card shown, or null while it is not known. */
    this.watch = null;
    this.entry?.addEventListener("click", () => this.#open());
  }

  /** A saved card is shown: ask whether it is watched (a request that comes late for another card is dropped). */
  async show(task) {
    this.watch = null;
    this.#draw();
    if (!this.entry) return;
    try {
      const watch = await getWatch(task.id);
      this.onChange(task.id, Boolean(watch.watching));
      if (this.current()?.id !== task.id) return;
      this.watch = watch;
      this.#draw();
    } catch {
      /* the entry stays "Watch card": a click asks again and says what is wrong */
    }
  }

  #draw() {
    if (!this.entry) return;
    const { pressed, key } = railView(this.watch);
    this.entry.setAttribute("aria-pressed", String(pressed));
    this.entry.dataset.watching = String(pressed);
    this.entry.title = t(`${key}.tooltip`);
    const label = this.entry.querySelector(".nav-link__label");
    if (label) label.textContent = t(`${key}.label`);
  }

  async #open() {
    const task = this.current();
    if (!task || !this.dialog) return;
    let watch = this.watch;
    if (!watch) {
      try {
        watch = await getWatch(task.id);
      } catch (error) {
        this.fail(error.detail ?? error.message);
        return;
      }
    }
    this.dialog.open({
      number: task.number,
      watch,
      onSave: async (types) => {
        const saved = await putWatch(task.id, types);
        this.onChange(task.id, true);
        if (this.current()?.id === task.id) this.watch = saved;
        this.#draw();
        this.announce(t("watch.saved", { number: task.number }));
      },
      onStop: async () => {
        await deleteWatch(task.id);
        this.onChange(task.id, false);
        if (this.current()?.id === task.id) this.watch = { ...watch, watching: false, types: [] };
        this.#draw();
        this.announce(t("watch.stopped", { number: task.number }));
      },
    });
  }
}
