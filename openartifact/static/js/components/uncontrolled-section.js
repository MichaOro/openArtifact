/* The section of the executions the SYSTEM ended without a stop by the owner (ADR-106: the application was restarted while they ran, nothing pointed
 * to them any more, an unexpected internal error), in the one window of components/system-overlay.js. It lists the unseen ones as long rows
 * (components/long-row.js, bordered): "#artifact/#execution", the title of the card, a chip for the kind of run, the pipeline, the reason and the times.
 * A click on a row opens the execution's flow page; the menu of a row offers Open, Rerun (the shared flow tasks/rerun.js with its confirmation when the
 * version differs) and Acknowledge; the footer of the section has Acknowledge all and "Show in the overview" (the Executions page with the filter).
 * Open and "Show in the overview" count as seen: they acknowledge first (the user has to be able to reach the page, the window would come back on it
 * otherwise). An acknowledged one is stored on the server and never comes back, in any browser.
 * Acknowledging means "the owner saw it" and happens only through the defined controls (ADR-106 addendum 2): "Acknowledge all", "Show in the overview",
 * a click (or Enter/Space on the focused row) on ONE row, the entries of a row's menu, and the close button (X) or Escape of the window, which
 * acknowledge all that are listed here (and nothing of the findings). The delay against a click that was not meant, the focus, the backdrop and the
 * one-window rule belong to the window (system-overlay.js). The decisions are in uncontrolled-model.js. */
import { rerunExecutions } from "../tasks/rerun.js";
import { resultMessage } from "../tasks/rerun-model.js";
import { formatDateTime } from "../tasks/history-format.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { ConfirmDialog } from "./confirm-dialog.js";
import { longRow } from "./long-row.js";
import { chip, make } from "./management-page.js";
import { flowUrl, overviewUrl, rowOf, unseenOf, without } from "./uncontrolled-model.js";

const LIST = "/api/executions?end_cause=any&acknowledged=false&limit=200";
const ACKNOWLEDGE = "/api/executions/acknowledge";

export class UncontrolledSection {
  /**
   * @param {{root: HTMLElement, window: {ready: () => boolean, changed: () => void}, confirm: ConfirmDialog}} options
   */
  constructor({ root, window: host, confirm }) {
    this.name = "executions";
    this.root = root;
    this.host = host;
    this.confirm = confirm;
    this.items = [];
    this.busy = false;
    this.heading = root.querySelector("[data-system-heading]");
    this.list = root.querySelector("[data-uncontrolled-list]");
    this.error = root.querySelector("[data-system-error]");
    this.ackAll = root.querySelector("[data-system-ack-all]");
    this.overview = root.querySelector("[data-uncontrolled-overview]");
    this.ackAll.addEventListener("click", () => this.host.ready() && this.acknowledge(null));
    this.overview.addEventListener("click", () => this.host.ready() && this.#go(overviewUrl(), null));
  }

  /** The number of unseen executions. */
  get count() {
    return this.items.length;
  }

  /** Read the list from the server (the window renders). A server that is away or a missing sign-in leaves the list as it was. */
  async load() {
    try {
      const page = await request(LIST);
      this.items = unseenOf(page.items);
    } catch {
      // not signed in or the server is away: nothing to report here
    }
  }

  /** The events of the page: new endings (read again) and acknowledgements elsewhere. */
  async onEvent(type, data) {
    if (type === "executions.uncontrolled") {
      await this.load();
      this.host.changed();
    }
    if (type === "executions.acknowledged") {
      this.items = without(this.items, data.ids);
      this.host.changed();
    }
  }

  render() {
    this.error.hidden = true;
    this.heading.textContent = t("uncontrolled.title", { count: this.items.length });
    this.list.replaceChildren(...this.items.map((execution) => this.#row(execution)));
    this.ackAll.disabled = this.busy;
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
      onOpen: () => this.host.ready() && this.#go(flowUrl(execution), [execution.id]),
      actions: [
        { label: t("uncontrolled.open"), icon: "list", onSelect: () => this.#go(flowUrl(execution), [execution.id]) },
        { label: t("uncontrolled.rerun"), icon: "rerun", onSelect: () => this.#rerun(execution) },
        { label: t("uncontrolled.acknowledge"), icon: "check", onSelect: () => this.acknowledge([execution.id]) },
      ],
      menuLabel: t("uncontrolled.actions_of", { name: row.name }),
    });
  }

  /** Going to an execution or to the overview counts as seen: acknowledge these (or all), then go (a failed acknowledgement never blocks the way,
   * otherwise the window would come back on the page the user wanted to reach). */
  async #go(url, ids) {
    try {
      await request(ACKNOWLEDGE, { method: "POST", body: JSON.stringify(ids ? { ids } : { all: true }) });
    } catch {
      // the window shows again on the next page; the way is open anyway
    }
    window.location.assign(url);
  }

  /** Acknowledge these (or all) on the server; the list follows the event, and at once for the caller. */
  async acknowledge(ids) {
    this.busy = true;
    try {
      await request(ACKNOWLEDGE, { method: "POST", body: JSON.stringify(ids ? { ids } : { all: true }) });
      this.items = ids ? without(this.items, ids) : [];
      this.busy = false; // before the render: the buttons of the list that follows are usable again
      this.host.changed();
    } catch (error) {
      this.#fail(error.message);
    } finally {
      this.busy = false;
    }
  }

  /** What the close button and Escape do: acknowledge all that are listed, with no render (the window is closing, the rest of it must not come back). */
  async acknowledgeOnClose() {
    if (this.items.length === 0) return;
    try {
      await request(ACKNOWLEDGE, { method: "POST", body: JSON.stringify({ all: true }) });
      this.items = [];
    } catch {
      // the window is closed already; they show again on the next load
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
        if (result.started > 0) await this.acknowledge([execution.id]);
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
