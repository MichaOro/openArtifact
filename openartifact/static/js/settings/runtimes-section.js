/* Settings > Run limits > Runtimes (ADR-116, addendum 2): one row per external runtime with its state and the buttons that install the
 * pinned version or go back to the previous one. The server decides everything (GET /api/settings/runtimes); the row only shows it:
 * the install button is on while the installed version differs from the pinned one, off ("Up to date: X") when they are equal, and a
 * row that cannot install says why, naming the setting. */
import { installRuntime, rollbackRuntime, runtimeStatuses } from "../agents/api.js";
import { installButton, stateText } from "../agents/runtime-model.js";
import { el } from "../agents/view.js";
import { t } from "../i18n.js";

/** The reason in the user's language, naming the setting; the server's own text for a reason this page does not know. */
function reasonText(row) {
  const key = { not_sandbox: "not_sandbox", network_off: "network_off", runner_unreachable: "runner_unreachable", tools_unreadable: "tools_unreadable" }[row.reason_code];
  return key ? t(`settings.runtimes.reason_${key}`) : row.reason;
}

export class RuntimesSection {
  /** @param {HTMLElement} root the section: [data-runtime-list] */
  constructor(root) {
    this.root = root;
    this.list = root.querySelector("[data-runtime-list]");
    /** The outcome of the last order per runtime, shown under its row until the next one. */
    this.messages = new Map();
    this.rows = [];
  }

  async load() {
    try {
      this.show(await runtimeStatuses());
    } catch {
      this.root.hidden = true; // only the operator may read it; the page has nothing to say to anyone else
    }
  }

  show(rows) {
    this.rows = rows;
    this.root.hidden = false;
    this.list.replaceChildren(...rows.map((row) => this.#row(row)));
  }

  #row(row) {
    const wrap = el("div", "st-col");
    wrap.dataset.runtime = row.runtime;
    wrap.append(el("h3", "st-subheading", row.label), el("p", "st-fact", stateText(row)));
    const buttons = el("div", "st-buttons");
    const main = installButton(row);
    const install = el("button", "button button--primary button--sm", main.label);
    install.type = "button";
    install.disabled = main.disabled;
    install.dataset.install = row.runtime;
    install.addEventListener("click", () => this.#order(row, installRuntime));
    buttons.append(install);
    if (row.previous) {
      const back = el("button", "button button--ghost button--sm", t("settings.runtimes.back_to", { version: row.previous }));
      back.type = "button";
      back.disabled = !row.can_rollback;
      back.dataset.rollback = row.runtime;
      back.addEventListener("click", () => this.#order(row, rollbackRuntime));
      buttons.append(back);
    }
    wrap.append(buttons);
    if (row.reason) {
      const why = el("p", "st-fact", reasonText(row));
      why.dataset.reason = row.runtime;
      wrap.append(why);
    }
    const message = this.messages.get(row.runtime);
    if (message) {
      const status = el("p", "st-status", message.text);
      status.setAttribute("role", message.ok ? "status" : "alert");
      status.dataset.outcome = row.runtime;
      wrap.append(status);
    }
    return wrap;
  }

  async #order(row, send) {
    this.messages.set(row.runtime, { ok: true, text: t("settings.runtimes.installing") });
    this.show(this.rows.map((r) => (r.runtime === row.runtime ? { ...r, installing: true } : r)));
    try {
      const done = await send(row.runtime);
      this.messages.set(row.runtime, done.ok ? { ok: true, text: t("settings.runtimes.done", { version: done.runtime.installed }) } : { ok: false, text: t("settings.runtimes.failed", { error: done.error }) });
      this.show(this.rows.map((r) => (r.runtime === row.runtime ? done.runtime : r)));
    } catch (problem) {
      const text = problem.status === 409 ? t("settings.runtimes.busy") : t("settings.runtimes.failed", { error: problem.detail?.message ?? problem.detail ?? problem.message });
      this.messages.set(row.runtime, { ok: false, text });
      await this.load();
    }
  }
}
