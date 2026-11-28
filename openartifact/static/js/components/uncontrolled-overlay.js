/* The overlay for the executions the SYSTEM ended without a stop by the owner (ADR-106: the application was restarted while they ran, nothing pointed
 * to them any more, an unexpected internal error). It opens by itself on every page of the application as soon as there is one that was not acknowledged,
 * at a load and live (the event `executions.uncontrolled`), and lists them as long rows (components/long-row.js, bordered): "#artifact/#execution", the
 * title of the card, a chip for the kind of run, the pipeline, the reason and the times. A click on a row opens the execution's flow page; the menu of a row
 * offers Open, Rerun (the shared flow tasks/rerun.js with its confirmation when the version differs) and Acknowledge; the footer has Acknowledge all and
 * "Show in the overview" (the Executions page with the filter). Open and "Show in the overview" count as seen: they acknowledge first (the user has to be
 * able to reach the page, the window would come back on it otherwise). An acknowledged one is stored on the server and never comes back, in any browser.
 * The window closes by itself when nothing unseen is left (that is not an acknowledgement).
 * Acknowledging means "the owner saw it" and happens only through the window's defined controls (ADR-106 addendum 2): "Acknowledge all", "Show in the
 * overview", a click (or Enter/Space on the focused row) on ONE row, the entries of a row's menu, and the close button (X) or Escape, which acknowledge all
 * that are listed. A click on the title, the texts, the empty footer, the backdrop (it does nothing: the window stays), the menu trigger, a reload do not. The
 * focus lands on the heading (not on a row), and for the first moments after it appears the window ignores a click or key on a row and on the footer
 * buttons: it can pop up under the pointer or while the owner types.
 * One per page (a module-level guard). The decisions are in uncontrolled-model.js. */
import { rerunExecutions } from "../tasks/rerun.js";
import { resultMessage } from "../tasks/rerun-model.js";
import { connectEvents } from "../tasks/events.js";
import { formatDateTime } from "../tasks/history-format.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { ConfirmDialog } from "./confirm-dialog.js";
import { longRow } from "./long-row.js";
import { chip, make } from "./management-page.js";
import { Modal } from "./modal.js";
import { ARM_MS, flowUrl, isArmed, mayShow, overviewUrl, rowOf, shouldBeOpen, unseenOf, without } from "./uncontrolled-model.js";

const LIST = "/api/executions?end_cause=any&acknowledged=false&limit=200";
let made = false;

export class UncontrolledOverlay {
  /** @param {{modal: Modal, confirm: ConfirmDialog}} options */
  constructor({ modal, confirm }) {
    this.modal = modal;
    this.confirm = confirm;
    this.executions = [];
    this.busy = false;
    this.shownAt = null;
    this.timer = null;
    const root = modal.dialog;
    this.title = root.querySelector(".modal__title");
    // the focus lands on the heading, never on something that acknowledges when it is activated (the shared Modal focuses [data-autofocus])
    this.title.tabIndex = -1;
    this.title.setAttribute("data-autofocus", "");
    root.addEventListener("close", () => this.#disarm());
    // The close button and Escape mean "I do not want to see this any more": they acknowledge all that are listed. The backdrop is not a close control:
    // a click on it does nothing (the capture listener keeps the shared Modal from closing). Escape inside an open row menu only closes that menu.
    this.source = null;
    const mark = () => {
      this.source = "close";
      window.setTimeout(() => (this.source = null), 0);
    };
    document.addEventListener(
      "keydown",
      (event) => {
        if (event.key === "Escape" && this.modal.isOpen && !event.target.closest?.(".menu")) mark();
      },
      true,
    );
    for (const button of root.querySelectorAll("[data-modal-close]")) button.addEventListener("click", mark, true);
    root.addEventListener(
      "click",
      (event) => {
        if (event.target === root) event.stopImmediatePropagation();
      },
      true,
    );
    modal.canClose = () => {
      if (this.source === "close") this.#acknowledge(null);
      return true;
    };
    this.list = root.querySelector("[data-uncontrolled-list]");
    this.error = root.querySelector("[data-uncontrolled-error]");
    this.ackAll = root.querySelector("[data-uncontrolled-ack-all]");
    this.overview = root.querySelector("[data-uncontrolled-overview]");
    this.ackAll.addEventListener("click", () => this.#ready() && this.#acknowledge(null));
    this.overview.addEventListener("click", () => this.#ready() && this.#go(overviewUrl(), null));
  }

  /** Ready for a deliberate action: shown long enough ago (see ARM_MS). */
  #ready() {
    return isArmed(this.shownAt, performance.now());
  }

  #arm() {
    this.shownAt = performance.now();
    const dialog = this.modal.dialog;
    delete dialog.dataset.armed;
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => {
      if (this.modal.isOpen) dialog.dataset.armed = "true";
    }, ARM_MS);
  }

  #disarm() {
    this.shownAt = null;
    window.clearTimeout(this.timer);
    delete this.modal.dialog.dataset.armed;
  }

  /** Read the list from the server and open or close the window by what is unseen. */
  async load() {
    try {
      const page = await request(LIST);
      this.executions = unseenOf(page.items);
    } catch {
      return; // not signed in or the server is away: nothing to report here
    }
    this.#render();
  }

  /** The events of the page: new endings and acknowledgements elsewhere. */
  onEvent(type, data) {
    if (type === "executions.uncontrolled") this.load();
    if (type === "executions.acknowledged") {
      this.executions = without(this.executions, data.ids);
      this.#render();
    }
  }

  #render() {
    this.error.hidden = true;
    if (!shouldBeOpen(this.executions)) {
      if (this.modal.isOpen) this.modal.close();
      return;
    }
    this.title.textContent = t("uncontrolled.title", { count: this.executions.length });
    this.list.replaceChildren(...this.executions.map((execution) => this.#row(execution)));
    this.ackAll.disabled = this.busy;
    if (!this.modal.isOpen) {
      this.#arm();
      this.modal.open();
    }
  }

  #row(execution) {
    const row = rowOf(execution);
    const kind = chip(t(`uncontrolled.kind_${row.kind}`));
    kind.dataset.kind = row.kind;
    const when = row.endedAt ? formatDateTime(row.endedAt) : formatDateTime(row.startedAt);
    const facts = [row.pipeline, row.reason, when].filter(Boolean).join(" · ");
    const note = make("span", "uncontrolled__note");
    const factsText = make("span", "uncontrolled__facts", facts);
    factsText.title = facts; // the whole line, since the row cuts it to its room
    note.append(kind, factsText);
    return longRow({
      title: row.title,
      number: `${row.number}/#${execution.number}`,
      note,
      label: t("uncontrolled.row_label", { name: row.name, title: row.title }),
      bordered: true,
      data: { uncontrolled: execution.id, cause: row.cause },
      onOpen: () => this.#ready() && this.#go(flowUrl(execution), [execution.id]),
      actions: [
        { label: t("uncontrolled.open"), icon: "list", onSelect: () => this.#go(flowUrl(execution), [execution.id]) },
        { label: t("uncontrolled.rerun"), icon: "rerun", onSelect: () => this.#rerun(execution) },
        { label: t("uncontrolled.acknowledge"), icon: "check", onSelect: () => this.#acknowledge([execution.id]) },
      ],
      menuLabel: t("uncontrolled.actions_of", { name: row.name }),
    });
  }

  /** Going to an execution or to the overview counts as seen: acknowledge these (or all), then go (a failed acknowledgement never blocks the way,
   * otherwise the overlay would come back on the page the user wanted to reach). */
  async #go(url, ids) {
    try {
      await request("/api/executions/acknowledge", { method: "POST", body: JSON.stringify(ids ? { ids } : { all: true }) });
    } catch {
      // the window shows again on the next page; the way is open anyway
    }
    window.location.assign(url);
  }

  /** Acknowledge these (or all) on the server; the list follows the event, and at once for the caller. */
  async #acknowledge(ids) {
    this.busy = true;
    try {
      await request("/api/executions/acknowledge", { method: "POST", body: JSON.stringify(ids ? { ids } : { all: true }) });
      this.executions = ids ? without(this.executions, ids) : [];
      this.#render();
    } catch (error) {
      this.#fail(error.message);
    } finally {
      this.busy = false;
    }
  }

  /** The shared rerun flow; an execution that started again counts as seen. */
  #rerun(execution) {
    rerunExecutions([execution], {
      confirm: this.confirm,
      labelOf: (item) => rowOf(item).name,
      onBusy: (busy) => {
        this.busy = busy;
        this.ackAll.disabled = busy;
      },
      onResult: async (result) => {
        if (result.started > 0) await this.#acknowledge([execution.id]);
        const message = resultMessage(result);
        if (message.refused) this.#fail(message.refused);
      },
    }).catch((error) => this.#fail(error.message));
  }

  #fail(message) {
    this.error.textContent = message;
    this.error.hidden = false;
  }
}

/** Start the overlay of this page (once): it needs the markup of base.html and does nothing on the sign-in page. */
export function startUncontrolledOverlay() {
  if (made || !mayShow(window.location.pathname)) return null;
  const dialog = document.getElementById("uncontrolled-modal");
  const confirm = document.getElementById("uncontrolled-confirm-modal");
  if (!dialog || !confirm) return null;
  made = true;
  const overlay = new UncontrolledOverlay({ modal: new Modal(dialog), confirm: new ConfirmDialog(new Modal(confirm)) });
  connectEvents({ onEvent: (type, data) => overlay.onEvent(type, data), onOpen: () => overlay.load(), onClosed: () => {} });
  return overlay;
}

startUncontrolledOverlay();
