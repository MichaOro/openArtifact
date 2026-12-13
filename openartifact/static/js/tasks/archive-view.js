/* The archive (ADR-071): the cards that were archived, read only, in the frame of the management pages (components/management-page.js).
 * Tiles on two thirds, the panel on one third with four tabs (Details, Comments, History, Context). The one thing that can be done
 * here is "Remove from archive": the card goes back on top of the lane it came from. The board's menu shows and hides this view.
 * "Show more" of a card's text opens the card in the board's own dialog, read only (tasks/main.js `showArchived`).
 *
 * The list bar of the management pages (components/list-filter-bar.js, ADR-176) filters, searches and orders it, and the server pages it
 * (card #586, ADR-180): the lane a card was archived from, the period, the status, the labels (every one), the parent, the pipeline and its
 * stage, the open questions; a click on a label of a row filters by it. The bar's values are in the address behind `archive.`, with
 * `view=archive` while the archive is shown, so Back, Forward, a reload and a link keep them. */
import { ClampedText } from "../components/clamped-text.js";
import { ListFilterBar } from "../components/list-filter-bar.js";
import { ManagementPage, cardBody, chip, make } from "../components/management-page.js";
import { stagesOf, listGraphs } from "../editor/api.js";
import { t } from "../i18n.js";
import { listActivity } from "./activity-api.js";
import { actorName, sentenceOf } from "./activity-model.js";
import {
  ARCHIVE_PREFIX,
  archiveAddress,
  archiveFilters,
  archiveInAddress,
  archiveQuery,
  archiveSorts,
  contextRows,
  labelOptions,
  laneOptions,
  pipelineOptions,
  stageOptions,
  stateOptions,
} from "./archive-model.js";
import { listArchive, unarchiveTask, getTask } from "./api.js";
import { listLabels } from "./label-api.js";
import { listLanes } from "./lanes.js";
import { listStates } from "./state-api.js";
import { kindOf } from "./comment-format.js";
import { listComments } from "./comments-api.js";
import { formatDateTime as when, formatDay as day } from "./history-format.js";

export class ArchiveView {
  /**
   * @param {object} options
   * @param {HTMLElement} options.root the element the page is built in
   * @param {() => {name: string, label: string}[]} options.fields the artifact fields
   * @param {(id: string) => string|null} options.parentTitle the title of a card of the board
   * @param {(task: object) => void} options.onRestored a card left the archive (the board takes it in)
   * @param {(task: object) => void} options.onOpen "Show more" of a card's text: the page shows the card in its read-only dialog
   * @param {(message: string) => void} options.onError
   */
  constructor({ root, fields, parentTitle, onRestored, onOpen, onError }) {
    this.root = root;
    this.fields = fields;
    this.parentTitle = parentTitle;
    this.onRestored = onRestored;
    this.onOpen = onOpen;
    this.onError = onError;
    this.visible = false;
    this.refresh = 0; // the pending reload of a burst of live events
    this.page = new ManagementPage(root, {
      name: "archive",
      label: t("archive.title"),
      placeholder: t("components.management.search"),
      emptyText: t("archive.empty"),
      itemKey: (task) => task.id,
      readOnly: true,
      filter: { bar: (row, { onChange }) => this.#bar(row, onChange), tagKey: "label", paged: true, emptyFiltered: t("archive.no_match") },
      onFilter: () => this.load(),
      tagsOf: (task) => (task.labels ?? []).map((label) => label.name),
      card: (task) => this.#card(task),
      panel: {
        placeholder: t("archive.select"),
        icon: () => "inbox",
        title: (task) => task.title,
        chips: (task) => [chip(`#${task.number}`), ...(task.archived_from_lane ? [chip(task.archived_from_lane)] : [])],
        tabs: () => [
          { key: "details", label: t("archive.tab_details"), render: (body, task) => this.#details(body, task) },
          { key: "comments", label: t("archive.tab_comments"), render: (body, task) => this.#comments(body, task) },
          { key: "history", label: t("archive.tab_history"), render: (body, task) => this.#history(body, task) },
          { key: "context", label: t("archive.tab_context"), render: (body, task) => this.#context(body, task) },
        ],
      },
    });
    const fit = () => window.requestAnimationFrame(() => this.#fit());
    window.addEventListener("resize", fit);
    window.addEventListener("scroll", fit, { passive: true });
    new MutationObserver(fit).observe(this.page.panel, { childList: true, attributes: true, attributeFilter: ["data-empty"] });
  }

  /** The list bar of the archive: the shared bar with the archive's filters and orders, its values in the address while it is shown. */
  #bar(row, onChange) {
    return new ListFilterBar(row, {
      name: "archive",
      label: t("archive.filter_label"),
      placeholder: t("components.management.search"),
      filters: archiveFilters((pipeline) => stagesOf(pipeline).then(stageOptions)),
      sorts: archiveSorts(),
      defaultSort: "archived",
      prefix: ARCHIVE_PREFIX,
      url: () => this.visible && archiveInAddress(window.location.search),
      onChange,
    });
  }

  /** Whether the board page's address asks for the archive (`?view=archive`: a reload, a link, Back). */
  static wanted() {
    return archiveInAddress(window.location.search);
  }

  /** Show or hide the view; showing reads the archive again. `history`: the change is a new entry of the address (a click in the menu);
   * without it the address already says it (Back, Forward, a reload) and the bar takes its values from there. */
  async show(on, { history = true } = {}) {
    this.visible = on;
    this.root.hidden = !on;
    const bar = this.page.bar;
    if (history) {
      const search = archiveAddress(window.location.search, on);
      const next = on ? bar.addressFor(search) : search;
      if (next !== window.location.search) window.history.pushState(window.history.state, "", `${window.location.pathname}${next}${window.location.hash}`);
    } else if (on) bar.readAddress({ notify: false });
    if (on) {
      this.#fit();
      this.#options();
      await this.load();
    }
  }

  /** The choices of the filters, from the board: lanes, values of the status, labels and pipelines (each that fails leaves its filter as
   * it is: the values of the address still apply). Read each time the archive is shown, so a lane or a label made meanwhile is there. */
  #options() {
    const bar = this.page.bar;
    const take = (key, read, shape) =>
      read()
        .then((answer) => bar.setOptions(key, shape(answer)))
        .catch(() => {});
    take("from_lane", listLanes, laneOptions);
    take("state", listStates, (answer) => stateOptions(answer.states ?? []));
    take("label", listLabels, (answer) => labelOptions(answer.labels ?? []));
    take("pipeline", () => listGraphs("pipeline"), pipelineOptions);
  }

  /** The preview panel may be as tall as the window leaves it: from where it sits (or sticks) to the bottom edge, so its text takes the rest
   * and scrolls inside (the panel is sticky: its top is the margin once the page has scrolled). Read again on resize, scroll and selection. */
  #fit() {
    const panel = this.page.panel;
    if (!this.visible || panel.hidden) return;
    const margin = 16;
    const top = Math.max(panel.getBoundingClientRect().top, margin);
    panel.style.setProperty("--mg-panel-max", `${Math.max(window.innerHeight - top - margin, 200)}px`);
  }

  /** Read the page of the archive the bar and the pager ask for; only the answer of the latest reading is drawn. A filter the server
   * refuses (a lane or a label of a link that is gone) says why. */
  async load() {
    if (!this.visible) return;
    try {
      const answer = await this.page.fresh((query) => listArchive(archiveQuery(query)));
      if (answer) this.page.setItems(answer.items, answer.total);
    } catch (error) {
      this.onError(error?.status === 422 && typeof error.detail === "string" ? error.detail : t("archive.load_failed"));
    }
  }

  /** The live events: the archive changed (a card came in or left), read it again while it is shown; a burst (one archive by
   * hand sends task.updated and board.updated) is read once. */
  handleEvent(type) {
    if (!this.visible || (type !== "board.updated" && type !== "task.updated" && type !== "task.deleted")) return;
    clearTimeout(this.refresh);
    this.refresh = setTimeout(() => this.visible && this.load(), 200);
  }

  #card(task) {
    const part = (value, before = "") => {
      const span = make("span");
      span.append(document.createTextNode(before), make("b", "", value));
      return span;
    };
    // where the card came from, not where it is (it is in the archive); a lane that no longer exists says so
    const facts = [part(task.archived_from_lane ?? t("archive.lane_gone"), `${t("archive.lane")}: `)];
    return cardBody({
      title: task.title,
      text: task.preview ?? task.body,
      chips: [chip(`#${task.number}`)],
      facts,
      date: task.archived_at ? part(day(task.archived_at), `${t("archive.archived")} `) : null,
    });
  }

  #loading(body) {
    body.append(make("p", "mg-card__facts", t("archive.loading")));
  }

  #failed(body) {
    body.replaceChildren(make("p", "mg-card__facts", t("archive.load_failed")));
  }

  #details(body, task) {
    this.#loading(body);
    getTask(task.id)
      .then((full) => {
        const text = full.body_resolved ?? full.body ?? "";
        const list = make("dl", "mg-facts");
        for (const [label, value] of [[t("archive.archived"), when(full.archived_at)], [t("archive.created"), when(full.created_at)]]) {
          list.append(make("dt", "", label), make("dd", "", value));
        }
        const remove = make("button", "button button--primary button--sm", t("archive.remove"));
        remove.type = "button";
        remove.dataset.unarchive = "";
        remove.addEventListener("click", async () => {
          remove.disabled = true;
          if (!(await this.restore(task))) remove.disabled = false;
        });
        const actions = make("div", "action-row");
        actions.append(remove);
        const section = make("section", "mg-section mg-section--fill");
        section.append(make("h3", "", t("archive.text")), new ClampedText({ text, label: t("archive.text"), empty: t("archive.no_text"), markdown: true, fill: true, onMore: () => this.onOpen(full) }).element);
        body.replaceChildren(section, list, actions);
      })
      .catch(() => this.#failed(body));
  }

  /** Take a card out of the archive (the panel's button and the rail of the read-only dialog); false when it failed. */
  async restore(task) {
    try {
      const restored = await unarchiveTask(task.id);
      this.page.setItems(
        this.page.items.filter((x) => x.id !== task.id),
        Math.max(0, this.page.total - 1),
      );
      this.onRestored(restored);
      this.load(); // the next card of the page fills the place
      return true;
    } catch {
      this.onError(t("archive.remove_failed"));
      return false;
    }
  }

  #comments(body, task) {
    this.#loading(body);
    listComments(task.id)
      .then((comments) => {
        if (!comments.length) return body.replaceChildren(make("p", "mg-card__facts", t("archive.no_comments")));
        const list = make("ul", "mg-uses");
        for (const comment of comments) {
          const item = make("li");
          const head = make("span", "mg-uses__kind", `${kindOf(comment).label} · ${when(comment.created_at)}`);
          item.append(head, make("div", "archive-text", comment.body));
          list.append(item);
        }
        body.replaceChildren(list);
      })
      .catch(() => this.#failed(body));
  }

  #history(body, task) {
    this.#loading(body);
    listActivity(task.id, { limit: 200 })
      .then(({ items }) => {
        if (!items.length) return body.replaceChildren(make("p", "mg-card__facts", t("archive.no_history")));
        const list = make("ul", "mg-uses");
        for (const entry of items) {
          const item = make("li");
          item.append(make("span", "mg-uses__kind", when(entry.created_at)), document.createTextNode(`${actorName(entry)} ${sentenceOf(entry)}`));
          list.append(item);
        }
        body.replaceChildren(list);
      })
      .catch(() => this.#failed(body));
  }

  #context(body, task) {
    const list = make("dl", "mg-facts");
    for (const row of contextRows(task, this.fields(), task.parent_id ? this.parentTitle(task.parent_id) : null)) {
      list.append(make("dt", "", row.label), make("dd", "", row.value));
    }
    body.replaceChildren(list);
  }
}
