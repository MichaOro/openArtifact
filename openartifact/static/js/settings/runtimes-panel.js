/* Settings > Personal > Runtimes (ADR-116, addendum 2): one row per external runtime with its state and the buttons that install the
 * pinned version or go back to the previous one. The server decides everything (GET /api/settings/runtimes); the row only shows it:
 * the install button is on while the installed version differs from the pinned one, off ("Up to date: X") when they are equal, and a
 * row that cannot install says why (a line under the row and the button's tooltip, which a keyboard reaches: aria-disabled keeps
 * the focus). The outcome of an order is the page's alert bar. Only the operator may read the status: for anyone else the tab is
 * not rendered visible by the server, and should the status still be refused (403) it is hidden (`onAvailable(false)`), never a panel that
 * fails. The status is read when the tab is opened (`load`), not at page open. */
import { AlertBar } from "../components/alert-bar.js";
import { attachTip } from "../components/info-tip.js";
import { installRuntime, rollbackRuntime, runtimeStatuses } from "../agents/api.js";
import { installButton, reasonText, stateText, stateTone } from "../agents/runtime-model.js";
import { el } from "../agents/view.js";
import { t } from "../i18n.js";

const SUCCESS_MS = 6000;

/** A button that is off but stays focusable (aria-disabled), so its reason can be read as a tooltip; a button off for no reason is `disabled`. */
function setOff(button, off, why) {
  if (!off) return;
  if (why) {
    button.setAttribute("aria-disabled", "true");
    attachTip(button, why);
  } else button.disabled = true;
}

export class RuntimesPanel {
  /**
   * @param {HTMLElement} root the tab panel with `[data-runtime-list]`
   * @param {{banner: AlertBar, onAvailable: (available: boolean) => void}} options
   */
  constructor(root, { banner, onAvailable }) {
    this.root = root;
    this.list = root.querySelector("[data-runtime-list]");
    this.banner = banner;
    this.onAvailable = onAvailable;
    this.rows = [];
    this.available = false;
    this.loaded = false;
  }

  /** Read the status once the tab is opened; a reconnect of the event stream asks again only if it was read before (`refresh`). */
  async load() {
    this.loaded = true;
    try {
      this.rows = await runtimeStatuses();
    } catch (problem) {
      // only the operator may read it (403): the page has nothing to say to anyone else; another failure says so in the panel and offers to ask again
      if (problem.status === 403) this.#available(false);
      else this.#drawUnreadable();
      return;
    }
    this.#available(true);
    this.#draw();
  }

  refresh() {
    return this.loaded ? this.load() : undefined;
  }

  /** The rows another tab or another place reports (`settings.changed`); nothing while the tab is not for this user. */
  show(rows) {
    if (!this.available) return;
    this.rows = rows;
    this.#draw();
  }

  #available(on) {
    this.available = on;
    if (!on) this.onAvailable(false);
  }

  /** The status could not be read (not a refusal): the tab is drawn, so it says what is wrong and lets the user ask again. */
  #drawUnreadable() {
    this.available = true;
    const item = el("li", "st-row");
    item.dataset.unreadable = "";
    const message = el("p", "field__help", t("settings.runtimes.unreadable"));
    message.setAttribute("role", "alert");
    const again = el("button", "button button--ghost button--sm", t("settings.runtimes.try_again"));
    again.type = "button";
    again.dataset.retry = "";
    again.addEventListener("click", () => this.load());
    item.append(message, again);
    this.list.replaceChildren(item);
  }

  /** The rows are drawn again; a person on a button keeps it (the new button takes the focus, and so shows its tooltip). */
  #draw() {
    const on = document.activeElement;
    const [name, runtime] = (this.list.contains(on) && Object.entries(on.dataset).find(([key]) => key === "install" || key === "rollback")) || [];
    if (name) on.blur(); // a removed element sends no blur: its tooltip would stay open
    this.list.replaceChildren(...this.rows.map((row) => this.#row(row)));
    if (name) this.list.querySelector(`[data-${name}="${runtime}"]`)?.focus();
  }

  #row(row) {
    const item = el("li", "st-row");
    item.dataset.runtime = row.runtime;
    const name = el("span", "st-row__name", row.label);
    name.append(" ", el("span", "field__hint", t("settings.runtimes.pinned", { version: row.pinned })));
    const badge = el("span", "card-label", stateText(row));
    badge.dataset.tone = stateTone(row);
    badge.dataset.state = row.state;
    const why = reasonText(row);
    const main = installButton(row);
    const install = el("button", "button button--primary button--sm", main.label);
    install.type = "button";
    install.dataset.install = row.runtime;
    if (row.installing) {
      // busy: aria-disabled like every off button that has something to say, and it says it is working
      install.setAttribute("aria-busy", "true");
      install.setAttribute("aria-disabled", "true");
    } else setOff(install, main.disabled, why);
    install.addEventListener("click", () => !main.disabled && this.#order(row, installRuntime));
    item.append(name, badge, install);
    if (row.previous) {
      const back = el("button", "button button--ghost button--sm", t("settings.runtimes.back_to", { version: row.previous }));
      back.type = "button";
      back.dataset.rollback = row.runtime;
      const off = !row.can_rollback || row.installing;
      setOff(back, off, !row.can_rollback && !row.installing ? why : null);
      back.addEventListener("click", () => !off && this.#order(row, rollbackRuntime));
      item.append(back);
    }
    if (why) {
      const note = el("p", "field__help st-row__note", why);
      note.dataset.reason = row.runtime;
      item.append(note);
    }
    return item;
  }

  async #order(row, send) {
    this.rows = this.rows.map((r) => (r.runtime === row.runtime ? { ...r, installing: true } : r));
    this.#draw();
    try {
      const done = await send(row.runtime);
      this.rows = this.rows.map((r) => (r.runtime === row.runtime ? done.runtime : r));
      this.#draw();
      if (done.ok) this.banner.show(t("settings.runtimes.done", { version: done.runtime.installed }), { tone: "info", autoHide: SUCCESS_MS });
      else this.banner.show(t("settings.runtimes.failed", { error: done.error }));
    } catch (problem) {
      this.banner.show(problem.status === 409 ? t("settings.runtimes.busy") : t("settings.runtimes.failed", { error: problem.detail?.message ?? problem.detail ?? problem.message }));
      await this.load();
    }
  }
}
