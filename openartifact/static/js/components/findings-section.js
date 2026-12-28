/* The section for what the start or the running application found that is wrong or weak (card #295; card #294 adds a failed cleaning pass): an unknown setting name (with "did you mean"), a weak security setting, a
 * directory that cannot be reached; one section of the one window of components/system-overlay.js. It lists the unacknowledged findings as long rows
 * (the bordered rows of the executions section): the headline with a chip for the severity, the explanation and the day of the first sighting.
 * INFORMATION ONLY: nothing here is opened, rerun or chosen; the cause is a matter for the configuration and the host. A row has one control, its
 * own "Acknowledge" button (no menu, no selection, the row itself is not a button), and the section has "Acknowledge all". The close button and Escape of
 * the window acknowledge NOTHING here (ADR-106 addendum 3): a finding is acknowledged on purpose, and it comes back at the next load until then.
 * An acknowledgement is stored on the server and the finding does not come back unless it changes (its fingerprint), in step with the other tabs
 * (the event `startup_findings.acknowledged`).
 * What is shared is used, not copied: the card body of the long row, the chip and the request helper. The decisions are in findings-model.js. */
import { formatDateTime } from "../tasks/history-format.js";
import { request } from "../http.js";
import { takeShellState } from "../shell-state.js";
import { t } from "../i18n.js";
import { icon } from "./icons.js";
import { cardBody, chip, make } from "./management-page.js";
import { describe, rowOf, unseenOf, without } from "./findings-model.js";

const LIST = "/api/startup-findings?acknowledged=false";
const ACKNOWLEDGE = "/api/startup-findings/acknowledge";

export class FindingsSection {
  /** @param {{root: HTMLElement, window: {ready: () => boolean, changed: () => void}}} options */
  constructor({ root, window: host }) {
    this.name = "findings";
    this.root = root;
    this.host = host;
    this.items = [];
    this.busy = false;
    this.heading = root.querySelector("[data-system-heading]");
    this.list = root.querySelector("[data-findings-list]");
    this.error = root.querySelector("[data-system-error]");
    this.ackAll = root.querySelector("[data-system-ack-all]");
    this.ackAll.addEventListener("click", () => this.host.ready() && this.acknowledge(null));
  }

  /** The number of unseen findings. */
  get count() {
    return this.items.length;
  }

  /** Read the unseen findings from the server (the window renders). A server that is away or a missing sign-in leaves the list as it was. */
  async load() {
    const first = takeShellState("findings"); // the first HTML carried them (shell-state.js): the first load asks for nothing
    if (first) {
      this.items = unseenOf(first);
      return;
    }
    try {
      this.items = unseenOf(await request(LIST));
    } catch {
      // not signed in or the server is away: nothing to report here
    }
  }

  /** The events of the page: an acknowledgement in another tab, and a finding raised or withdrawn while the application runs (card #294). */
  onEvent(type, data) {
    if (type === "startup_findings.acknowledged") {
      this.items = without(this.items, data.ids);
      this.host.changed();
    } else if (type === "startup_findings.changed") {
      this.load().then(() => this.host.changed());
    }
  }

  render() {
    this.error.hidden = true;
    this.heading.textContent = t("findings.title", { count: this.items.length });
    this.list.replaceChildren(...this.items.map((finding) => this.#row(finding)));
    this.ackAll.disabled = this.busy;
  }

  #row(finding) {
    const row = rowOf(finding);
    const words = describe(finding);
    const headline = t(`findings.headline_${words.headline.name}`, words.headline.params);
    const detail = words.detail ? t(`findings.detail_${words.detail.name}`, words.detail.params) : row.message;
    const item = make("li", "long-row glass long-row--bordered findings__row");
    item.dataset.finding = row.id;
    item.dataset.severity = row.severity;
    const text = make("span", "findings__detail", detail);
    text.title = row.message;
    const body = make("div", "long-row__open findings__body");
    body.append(
      cardBody({
        title: headline,
        chips: [chip(t(`findings.severity_${row.severity}`))],
        facts: [text],
        date: row.seenAt ? formatDateTime(row.seenAt) : null,
      }),
    );
    item.append(body);
    const label = t("findings.acknowledge_one", { headline });
    const button = make("button", "icon-button icon-button--sm long-row__menu findings__ack");
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.dataset.findingAck = row.id;
    button.append(icon("check"));
    button.addEventListener("click", () => this.host.ready() && this.acknowledge([row.id]));
    item.append(button);
    return item;
  }

  /** Acknowledge these (or all) on the server; the list follows at once for this tab, the event brings the others along. */
  async acknowledge(ids) {
    this.busy = true;
    try {
      await request(ACKNOWLEDGE, { method: "POST", body: JSON.stringify(ids ? { ids } : { all: true }) });
      this.items = ids ? without(this.items, ids) : [];
      this.busy = false; // before the render: the buttons of the list that follows are usable again
      this.host.changed();
    } catch (error) {
      this.error.textContent = error.message;
      this.error.hidden = false;
    } finally {
      this.busy = false;
    }
  }
}
