/* The board: owns the task state and the DOM of the lanes (which can be added and deleted while the page is open).
 *
 * Everything that changes a task funnels through upsert()/remove(), no matter where the
 * change came from (own API response, SSE event from any tab, optimistic drag & drop).
 * Both are idempotent, so the same change arriving twice is harmless.
 * Content is always set via textContent (never innerHTML). */
import { applyMarks, applyTone } from "./card-marks.js";
import { foreignFns, shows } from "./board-parts.js";
import { cardChips } from "./card-chips.js";
import { waitingCount } from "./question-model.js";
import { childrenWaiting } from "./wait-model.js";
import { cardPreview, previewSegments } from "./body-model.js";
import { renderBody } from "./references.js";
import { BoardFeed } from "./board-feed.js";
import { CardRenderMemo, renderKey } from "./card-render-key.js";
import { AlertBar } from "../components/alert-bar.js";
import { InlineName } from "../components/inline-name.js";
import { longRow } from "../components/long-row.js";
import { matches } from "./board-search-model.js";
import { comparator, describe as describeRule, effectiveCriteria } from "./sort-model.js";
import { KEYS, readStorage, writeStorage } from "../storage.js";
import { archivedCount, childCount, hasAccordion, isOpen, laneGrouped, listHeight, plan as groupPlan, readOpen, rowLabel, showGroupExpand, writeOpen } from "./grouping-model.js";
import { groupNodes } from "./group-nodes.js";
import { isScrollable } from "../components/copy-model.js";
import { IconList } from "../components/icon-list.js";
import { layoutOf } from "../components/card-id-model.js";
import { syncCardIcons } from "../components/card-id-icon.js";
import { collapsedOf } from "./lane-collapse-model.js";
import { LaneHeader } from "./lane-header.js";
import { resolve } from "./lane-header-model.js";
import { landingPosition, positionBetween as pinBetween } from "./pin-model.js";
import { closeCheck, placesText, progressMode, progressOf, shownIn } from "./progress-model.js";
import { setProgress } from "../components/progress.js";
import { defineVariant } from "../components/icon-list-model.js";
import { BOARD_CARD_ICONS, rowSlots } from "./card-icon-row-model.js";
import { icon } from "../components/icons.js";
import { language, plural, t, tn } from "../i18n.js";

const LANE_NAME_MAX_LENGTH = 40;

/** What stands at the right of the head row of an accordion: a flexible icon list (icon-list.js) whose only entry so far is the expand control. */
const GROUP_TOOLS = defineVariant({ name: "accordion head", allow: ["expand"], order: { expand: 10 }, attrs: { key: "groupTool" } });
/** The accordion's list shows this many rows before it scrolls (and the expand control appears). */
const GROUP_ROWS = 3;

export class Board {
  /**
   * @param {object} options
   * @param {() => Promise<object[]>} options.loadTasks
   * @param {(status: string, title: string) => Promise<unknown>} options.renameLane saves a title typed into a lane's name
   * @param {(status: string, collapsed: boolean) => Promise<unknown>} [options.saveCollapsed] saves that a lane is folded or unfolded
   */
  constructor({ loadTasks, renameLane, saveCollapsed = async () => {} }) {
    this.loadTasks = loadTasks;
    this.renameLane = renameLane;
    this.saveCollapsed = saveCollapsed;
    this.element = document.querySelector(".board");
    this.template = document.getElementById("task-card-template");
    this.laneTemplate = document.getElementById("lane-template");
    this.alert = new AlertBar();
    this.liveRegion = document.querySelector("[data-live-region]");

    this.loaded = false;
    /** The plans of the card slots (ADR-131, addendum 27), made once by the page (`setParts`): until then the board draws what it always drew.
     * `chips` and `marks` say whether those built-in parts run, `cardFns` and `actionFns` are the functions of the foreign parts (called per card,
     * no import), `del` whether the bin is drawn. */
    this.parts = { chips: true, marks: true, del: true, cardFns: [], actionFns: [] };
    /** The mode that reorders the lanes (ADR-092): the lanes show their handles and the cards stay where they are. */
    this.reordering = false;
    /** The board search (ADR-091): the plan from board-search-model.js, or null while nothing is typed; `kept` are cards that stay shown. */
    this.filter = null;
    /** The card state (ADR-097): `{title, states}` from `GET /api/board/states`, or null until it is known. */
    this.states = null;
    /** The card labels (ADR-098): `{labels}` from `GET /api/board/labels`, or null until it is known (the chips come with the cards). */
    this.labels = null;
    /** The lanes folded to a strip of number icons (card #213, ADR-115), by key: the state is the lane's own on the server (every device shows the same). */
    this.collapsed = new Set();
    /** What the lane headers show (ADR-115): `{default, lanes}` from `GET /api/board/lane-header`, or null until it is known (every element is shown then). */
    this.headerConfig = null;
    /** The sort rules (ADR-107): `{default, lanes}` from `GET /api/board/sort`, or null until they are known (the lanes keep the positions). */
    this.sort = null;
    /** The comparison of a sorted lane by its status, made once per change of the rules, the lanes' names or the definitions. */
    this.sortCompares = new Map();
    /** The board view (ADR-095): "classic" or "grouped". Grouped draws a card with a parent as a row in the accordion of its parent. */
    this.view = "classic";
    this.progressMode = "both"; // the setting *Parent progress*: how a parent card shows its children (the bar and the number, the bar, the number)
    /** What the Grouped view makes of the cards now (grouping-model.js `plan`), or null in the classic view. */
    this.grouping = null;
    /** What the user chose per accordion, `Map<cardId, open>` (kept in the browser); a card without a choice follows `groupsOpen`. */
    this.openGroups = readOpen(readStorage(KEYS.boardGroups));
    /** The personal setting *Accordions*: whether an accordion without a choice of the user is open. */
    this.groupsOpen = false;
    /** Called with the task of a card whose children were asked for, and which block to look at: `"active"` (the expand control of its
     * accordion) or `"archived"` (its "+N archived" row or the link in the classic view). */
    this.onOpenChildren = null;
    /** The icon list in the head row of each accordion, by card id, and what watches the size of the lists (the expand control follows it). */
    this.groupTools = new Map();
    this.listWatch = typeof ResizeObserver === "function" ? new ResizeObserver((entries) => entries.forEach((entry) => {
      this.#fitList(entry.target); // a font or a width that changes a row's height changes the three rows too
      this.#syncExpand(entry.target);
    })) : null;
    /** Called with the task of a row of an accordion that was clicked (the card is opened as if its own card had been). */
    this.onOpenRow = null;
    /** True while a load adds many cards: the board is arranged once at the end, not after each card. */
    this.batching = false;
    /** The events of the live stream, as ONE change per frame (`queueUpsert`, `queueRemove`, `queueLoad`; board-feed.js). */
    this.feed = new BoardFeed((change) => this.#applyFeed(change));
    /** The key each card was drawn with: a resume draws only the cards whose render inputs changed (card-render-key.js). */
    this.memo = new CardRenderMemo();
    /** What the render of a card reads that is not in the card (card-render-key.js), made once per batch; null outside one. */
    this.renderContext = null;
    /** Called after a card was added, changed or removed (the search updates its line and keeps the focus sensible). */
    this.onChange = null;
    /** Called when the card that has the focus is hidden by the search (the search takes the focus so it does not fall to the page). */
    this.onFocusLost = null;
    /** @type {Set<string>} */ this.kept = new Set();
    /** @type {Map<string, object>} */ this.runs = new Map();
    /** @type {Set<string>} */ this.locked = new Set();
    /** @type {Map<string, object>} */ this.tasks = new Map();
    /** @type {Map<string, HTMLElement>} */ this.cards = new Map();
    /** The icon list in the corner of each card (card-icon-row-model.js): the buttons of other parts, watch, pin, the bin. */
    /** @type {WeakMap<HTMLElement, IconList>} */ this.cardIcons = new WeakMap();
    /** @type {Map<string, {section: HTMLElement, list: HTMLElement, count: HTMLElement, name: InlineName, title: string, hue: string, style: string}>} */
    this.lanes = new Map();
    document.querySelectorAll("[data-lane]").forEach((section) => {
      this.lanes.set(section.dataset.lane, this.#adopt(section));
    });

    this.alert.onRetry(() => this.load());
    this.element.addEventListener("click", (event) => {
      this.#groupClick(event);
      const fold = event.target.closest("[data-lane-collapse]");
      if (fold) this.toggleCollapse(fold.closest("[data-lane]").dataset.lane);
      const icon = event.target.closest("[data-lane-strip] [data-task-id]");
      const task = icon && this.tasks.get(icon.dataset.taskId);
      if (task) this.onOpenRow?.(task); // an icon opens its card like the card itself
    });
    for (const [status, lane] of this.lanes) if (lane.section.classList.contains("lane--collapsed")) this.collapsed.add(status); // as the page was drawn
    this.#applyCollapse();
  }

  /** What the lane headers show (ADR-115): the board's default and the choices of every lane, as the server answers. A lane shows what it chose itself
   * and, for the rest, the default; every element is shown while nothing is known or switched off. */
  setHeaderConfig(config) {
    this.headerConfig = config;
    for (const lane of this.lanes.values()) lane.header.update({ shown: this.#shownFor(lane) });
  }

  #shownFor(lane) {
    const own = this.headerConfig?.lanes.find((item) => item.id === lane.id) ?? null;
    return resolve(own ?? {}, this.headerConfig?.default ?? {});
  }

  /** Whether the header of a lane offers an element (`count`, `sort`, `add`, `collapse`) now, directly or in its popup. */
  headerShows(status, key) {
    return this.lanes.get(status)?.header.offers(key) ?? false;
  }

  /** Whether a lane is folded to its strip. */
  isCollapsed(status) {
    return this.collapsed.has(status);
  }

  /** Fold a lane to its strip, or unfold it; the others are not touched and no card changes. It is drawn at once and saved with the lane (the answer
   * of the server, or the event `board.lanes` of another device, draws the same); a refusal puts it back. */
  async toggleCollapse(status) {
    const folded = !this.collapsed.has(status);
    this.#setCollapsed(status, folded);
    try {
      await this.saveCollapsed(status, folded);
    } catch (error) {
      this.#setCollapsed(status, !folded);
      this.showError(error.message || t("lane.collapse_failed"));
    }
  }

  #setCollapsed(status, folded) {
    if (folded) this.collapsed.add(status);
    else this.collapsed.delete(status);
    this.#applyCollapse();
  }

  /** Draw the folded and the unfolded lanes: the class, the button's name, the strip with the icons (the folded lane's narrow width is the stylesheet's, from the class). */
  #applyCollapse() {
    for (const [status, lane] of this.lanes) {
      const folded = this.collapsed.has(status);
      lane.section.classList.toggle("lane--collapsed", folded);
      lane.strip.hidden = !folded;
      lane.header.update({ collapsed: folded });
      lane.name.element.inert = folded; // the name is only read in a strip: no renaming by a click that was meant for the strip
      const button = lane.section.querySelector("[data-lane-collapse]");
      button.setAttribute("aria-expanded", String(!folded));
      button.setAttribute("aria-label", folded ? t("lane.expand_title", { title: lane.title }) : t("lane.collapse_title", { title: lane.title }));
      button.title = folded ? t("lane.expand") : t("lane.collapse");
    }
    this.#renderStrips();
  }

  /** Draw the strips again from the order of the cards (a drag of an icon moves the real card and the strip follows). */
  refreshStrips() {
    this.#renderStrips();
  }

  /** The icon of a card in its collapsed lane's strip (the button), or null. */
  stripIcon(id) {
    return [...this.element.querySelectorAll("[data-lane-strip] [data-task-id]")].find((entry) => entry.dataset.taskId === id)?.firstElementChild ?? null;
  }

  /** The strip of every folded lane: one icon per card that is drawn in the lane (the search and the Grouped view hide cards as they do in the lane),
   * all as big as the highest number of ALL the cards of the lane needs (also those a search hides), in the order of the lane. */
  #renderStrips() {
    for (const [status, lane] of this.lanes) {
      if (!this.collapsed.has(status)) {
        if (lane.strip.firstChild) lane.strip.replaceChildren(); // an unfolded lane keeps no icons
        continue;
      }
      const known = [...lane.list.children].map((card) => ({ card, task: this.tasks.get(card.dataset.taskId) })).filter((entry) => entry.task);
      const items = known.filter(({ card }) => !card.hidden).map(({ task }) => ({ id: task.id, number: task.number, title: task.title }));
      syncCardIcons(lane.strip, items, layoutOf(known.map(({ task }) => task.number))); // the lines follow ALL cards of the lane, a search or the grouped view does not change them
    }
  }

  /** The plans of the slots `openartifact.board.card-parts` and `.card-actions` (`planParts`, once per page). The cards that are there are drawn again,
   * once; every card after that costs a loop over the functions of the foreign parts, and no import. */
  setParts({ cardParts = null, cardActions = null } = {}) {
    this.memo.clear(); // every card reads the parts
    this.parts = {
      chips: shows(cardParts, "chips"),
      marks: shows(cardParts, "marks"),
      del: shows(cardActions, "delete"),
      cardFns: foreignFns(cardParts),
      actionFns: foreignFns(cardActions),
    };
    for (const [id, card] of this.cards) {
      const task = this.tasks.get(id);
      if (task) this.#renderContent(card, task);
    }
  }

  /** Whether the bin is drawn on the cards (the part `delete` of `openartifact.board.card-actions` may be hidden by the layout). */
  get deleteShown() {
    return this.parts.del;
  }

  /** The values of the card state and the title of the field (ADR-097): `{title, states}` as the server answers. A change of the values draws the
   * chips of every card again ("Show on card" of a value may have changed). */
  setStates(states) {
    if (JSON.stringify(states) !== JSON.stringify(this.states)) this.memo.clear(); // the chips of every card read the values; a reconnect reads them again unchanged and must not defeat the skip of a resume
    this.states = states;
    for (const [id, card] of this.cards) this.#renderChips(card, this.tasks.get(id));
    this.#sortChanged();
  }

  /** The labels the user defined (ADR-098): the dialog's field and picker read them from here; a change draws the chips of every card again. */
  setLabels(labels) {
    if (JSON.stringify(labels) !== JSON.stringify(this.labels)) this.memo.clear(); // the chips of every card read the labels; unchanged on a reconnect, so the memo stays
    this.labels = labels;
    for (const [id, card] of this.cards) this.#renderChips(card, this.tasks.get(id));
    this.#sortChanged();
  }

  /** The sort rules (ADR-107): the board's default and the rule of every lane. A lane with a rule orders its cards by it (a view: the positions stay);
   * the lanes that are sorted show a small icon with the rule in words. */
  setSort(sort) {
    this.sort = sort;
    this.#sortChanged();
  }

  /** Whether a lane is ordered by a rule now (its own, or the board's default while the lane takes it). */
  isSorted(status) {
    return this.#sortFor(status) !== null;
  }

  /** The rule of a lane in words ("Status, then Created (descending)"), or null when the lane keeps the positions. */
  sortSummary(status) {
    return this.#sortFor(status)?.summary ?? null;
  }

  /** The comparison and the words of the lane's rule, or null; kept until something it depends on changes. */
  #sortFor(status) {
    if (this.sortCompares.has(status)) return this.sortCompares.get(status);
    const title = this.laneTitle(status).toLowerCase();
    const own = this.sort?.lanes?.find((lane) => lane.name.toLowerCase() === title) ?? null;
    const criteria = this.sort ? effectiveCriteria(own, this.sort.default) : null;
    const made = criteria
      ? {
          // "Running now" is live state of this page: a card is running while it is being processed (`locked`)
          compare: comparator(criteria, { states: this.states?.states ?? [], labels: this.labels?.labels ?? [], isRunning: (card) => this.locked.has(card.id) }, language()),
          usesRunning: criteria.some((c) => c.key === "running"),
          summary: describeRule(criteria, {
            label: (key) => (key === "state" ? this.states?.title || t("nav.state.label") : t(`sort.criterion.${key}`)),
            descending: t("sort.descending"),
            then: t("sort.then"),
          }),
        }
      : null;
    this.sortCompares.set(status, made);
    return made;
  }

  /** The rules, the names of the lanes or the definitions changed: order the sorted lanes again and show which lanes are sorted. */
  #sortChanged() {
    this.sortCompares.clear();
    for (const [status, lane] of this.lanes) {
      const rule = this.#sortFor(status);
      const mark = lane.section.querySelector("[data-lane-sort]");
      lane.header.update({ sorted: rule !== null });
      if (mark) {
        mark.title = rule ? t("sort.sorted_by", { rule: rule.summary }) : "";
        mark.setAttribute("aria-label", rule ? t("sort.sorted_by", { rule: rule.summary }) : "");
      }
      lane.section.classList.toggle("lane--sorted", rule !== null);
      this.#resort(lane, rule ? rule.compare : (a, b) => this.#compare(a, b)); // no rule: the positions again
    }
    this.#renderStrips();
  }

  /** The cards of a sorted lane in the order of its rule; only a card that is not where the rule puts it is moved in the page. */
  #resort(lane, compare) {
    const cards = [...lane.list.children].filter((c) => this.tasks.has(c.dataset.taskId));
    const wanted = cards.map((c) => this.tasks.get(c.dataset.taskId)).sort(compare);
    let at = lane.list.firstElementChild;
    for (const task of wanted) {
      const card = this.cards.get(task.id);
      if (card === at) at = at.nextElementSibling;
      else lane.list.insertBefore(card, at);
    }
  }

  /** The card a dropped card would stand before in a sorted lane (null: the end): where the rule puts it, whatever the pointer says. */
  ruleReference(status, task) {
    const rule = this.#sortFor(status);
    const list = this.lanes.get(status)?.list;
    if (!rule || !list) return undefined;
    return [...list.children].find((other) => {
      const o = this.tasks.get(other.dataset.taskId);
      return o && o.id !== task.id && rule.compare(task, o) < 0;
    }) ?? null;
  }

  /** The chips of a card: its status and its labels as ONE collection, sorted by text, the first few and then a dashed "+k" (`card-chips.js`). Only
   * the values and labels whose "Show on card" is on take part; the marks of the card rules are drawn apart, after these. */
  #renderChips(card, task) {
    const list = card.querySelector(".task-card__tags");
    if (!list || !task) return;
    const { shown, more, rest: hidden } = this.parts.chips ? cardChips(task, this.states, this.labels, { locale: language() }) : { shown: [], more: 0, rest: [] };
    const waiting = this.parts.chips ? waitingCount(task) : null; // an open question to the user (ADR-103): its own chip, before the collection
    const children = this.parts.chips ? childrenWaiting(task) : null; // the card waits for its children (ADR-182): its own chip as well
    list.replaceChildren(
      ...(waiting === null ? [] : [this.#waitingChip(waiting)]),
      ...(children === null ? [] : [this.#childrenChip(children)]),
      ...shown.map((chip) => {
        const item = document.createElement("li");
        item.className = "card-label card-tag";
        item.dataset.chipKind = chip.kind;
        applyTone(item, chip);
        item.dataset.chipId = chip.id;
        item.textContent = chip.text;
        item.title = chip.text;
        return item;
      }),
    );
    if (more) {
      const rest = document.createElement("li");
      rest.className = "card-label card-tag card-tag--more";
      rest.textContent = `+${more}`;
      rest.title = hidden.map((chip) => chip.text).join(", ");
      list.append(rest);
    }
    const extra = this.parts.cardFns.length ? this.#extraChips(task, card) : [];
    if (extra.length) list.append(...extra);
    list.hidden = shown.length === 0 && waiting === null && children === null && extra.length === 0;
  }

  /** The chips the foreign parts of `openartifact.board.card-parts` give this card, drawn like the card's own; a part that throws gives none. */
  #extraChips(task, card) {
    const chips = [];
    for (const part of this.parts.cardFns) {
      let given;
      try {
        given = part(task, card);
      } catch (problem) {
        console.error("openartifact.board.card-parts: a part failed and is skipped for this card", problem);
        continue;
      }
      for (const chip of Array.isArray(given) ? given : [given]) {
        if (!chip || typeof chip.text !== "string") continue;
        const item = document.createElement("li");
        item.className = "card-label card-tag";
        item.dataset.chipKind = "extra";
        applyTone(item, { tone: chip.tone ?? "neutral", hex: chip.hex });
        item.textContent = chip.text;
        item.title = chip.title ?? chip.text;
        chips.push(item);
      }
    }
    return chips;
  }

  /** The buttons the foreign parts of `openartifact.board.card-actions` give this card (one entry of the card's icon row, left of the watch icon and
   * the pin) and the bin when the layout hides it. A click on such a button is not a click on the card. Returns how many buttons there are. */
  #renderActions(card, task) {
    const icons = this.#iconsOf(card);
    if (!this.parts.del) {
      icons.remove("delete");
      card.querySelector("[data-delete-task]")?.remove();
    }
    if (!this.parts.actionFns.length) return 0;
    let row = icons.element("actions");
    if (!row) {
      row = document.createElement("span");
      row.className = "task-card__actions";
      icons.add({ key: "actions", element: row });
    }
    const buttons = [];
    for (const part of this.parts.actionFns) {
      let action;
      try {
        action = part(task);
      } catch (problem) {
        console.error("openartifact.board.card-actions: a part failed and is skipped for this card", problem);
        continue;
      }
      if (!action || typeof action.run !== "function") continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "icon-button icon-button--quiet icon-button--sm";
      button.setAttribute("aria-label", action.label ?? "");
      button.title = action.label ?? "";
      if (action.icon) button.append(icon(action.icon));
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        try {
          action.run(task);
        } catch (problem) {
          console.error("openartifact.board.card-actions: an action failed", problem);
        }
      });
      buttons.push(button);
    }
    row.replaceChildren(...buttons);
    icons.set("actions", buttons.length > 0);
    return buttons.length;
  }

  /** The icon row in the corner of a card (made once per card, from the buttons of the card's template). */
  #iconsOf(card) {
    let icons = this.cardIcons.get(card);
    if (icons) return icons;
    icons = new IconList(card.querySelector("[data-card-icons]"), BOARD_CARD_ICONS);
    const own = { watch: "[data-watch-task]", pin: "[data-pin-task]", delete: "[data-delete-task]" };
    for (const [key, selector] of Object.entries(own)) {
      const element = card.querySelector(selector);
      if (element) icons.add({ key, element, visible: key === "delete" });
    }
    this.cardIcons.set(card, icons);
    return icons;
  }

  /** A card as the board will know it once the events that came before are applied: the one place that reads a card for a live event. An event of
   * the card that waits for its frame is read from the queue and NOT applied (a burst stays one draw per frame); an unknown card is `undefined`. */
  known(id) {
    if (this.feed.has(id)) return this.feed.peek(id);
    return this.tasks.get(id);
  }

  /** Whether the acting person watches a card (ADR-149 addendum 1): the watch icon in the card's corner appears or goes at once. */
  setWatched(id, watched) {
    const task = this.known(id);
    if (!task) return;
    // An event carries no `watched` (only the list says it): a waiting task has none and the frame keeps the board's, so the board's flag is the current one.
    const current = task.watched ?? this.tasks.get(id)?.watched;
    if (Boolean(current) === Boolean(watched)) return;
    task.watched = Boolean(watched);
    this.memo.forget(id); // the card changed in place: what it was drawn with is no longer what it shows
    const card = this.cards.get(id);
    if (card) this.#renderIcons(card, task, this.#iconsOf(card).element("actions")?.childElementCount ?? 0);
  }

  /** The watch icon and the pin of a card: shown while the card is watched or pinned, with their names; the room the row keeps (`--card-icon-slots`). */
  #renderIcons(card, task, actions) {
    const icons = this.#iconsOf(card);
    icons.set("watch", Boolean(task.watched));
    icons.set("pin", Boolean(task.pinned));
    icons.element("watch")?.setAttribute("aria-label", t("tasks.board.watching_title", { title: task.title }));
    icons.element("pin")?.setAttribute("aria-label", t("tasks.board.unpin_title", { title: task.title }));
    const del = Boolean(icons.element("delete"));
    card.style.setProperty("--card-icon-slots", String(rowSlots({ watched: task.watched, pinned: task.pinned, del, actions })));
  }

  /** The chip of a card with open questions: "waiting for you" in the chip component's own look, with its own tone. */
  #waitingChip(count) {
    const chip = document.createElement("li");
    chip.className = "card-label card-tag";
    chip.dataset.tone = "yellow";
    chip.dataset.chipKind = "question";
    chip.textContent = t("tasks.board.waiting_for_you");
    chip.title = plural("tasks.board.open_questions", count);
    return chip;
  }

  /** The chip of a card that waits for its children (ADR-182): the same chip component, a calm tone; the title says how far the children are. */
  #childrenChip({ done, total, remembered }) {
    const chip = document.createElement("li");
    chip.className = "card-label card-tag";
    chip.dataset.tone = "blue";
    chip.dataset.chipKind = "waiting-children";
    chip.textContent = t("tasks.board.waiting_for_children");
    chip.title = remembered ? t("tasks.board.waiting_for_children_woken", { done, total }) : t("tasks.board.waiting_for_children_title", { done, total });
    return chip;
  }

  /** The number of open questions of a card changed (`task.questions`, ADR-103): draw its chips again. */
  setOpenQuestions(id, count) {
    const task = this.known(id);
    if (!task) return;
    task.open_questions = count;
    this.memo.forget(id);
    const card = this.cards.get(id);
    if (card) this.#renderChips(card, task);
  }

  /** The setting *Parent progress* ("both", "bar" or "number"): how the progress row of a parent card shows its children; the check mark stays in every
   * mode, and the row keeps its width. */
  setProgressMode(value) {
    const next = progressMode(value);
    if (next === this.progressMode) return;
    this.progressMode = next;
    this.memo.clear(); // the progress row of every parent reads it
    for (const [id, card] of this.cards) this.#renderProgress(card, this.tasks.get(id));
  }

  /** The board view: "classic" (every card in its lane) or "grouped" (a card with a parent is a row under its parent; ADR-095). */
  setView(view) {
    const next = view === "grouped" ? "grouped" : "classic";
    if (next === this.view) return;
    this.view = next;
    this.#refresh();
  }

  get grouped() {
    return this.view === "grouped";
  }

  /** The setting *Accordions* ("open" or "closed"): the state of an accordion the user has not touched. A change of it forgets the choices
   * made by hand, so it takes effect at once; the first value only says where to start. */
  setGroupsDefault(value, { first = false } = {}) {
    const open = value === "open";
    if (open === this.groupsOpen && !first) return;
    const changed = open !== this.groupsOpen;
    this.groupsOpen = open;
    if (changed && !first) {
      this.openGroups.clear();
      writeStorage(KEYS.boardGroups, writeOpen(this.openGroups));
    }
    this.#renderGroups();
  }

  /** Lane order as shown on screen (left to right). */
  get statuses() {
    return [...this.lanes.keys()];
  }

  laneTitle(status) {
    return this.lanes.get(status)?.title ?? status;
  }

  /** Show only the cards a search plan keeps (`null`: all). No card is built again: each one is shown or hidden. A card the user just made stays
   * shown until the query changes (`keepVisible`). Returns `{shown, total}`. */
  setFilter(plan) {
    this.filter = plan && plan.kind !== "all" ? plan : null;
    this.kept.clear();
    return this.refilter();
  }

  /** Whether a card is hidden now: by the Grouped view (it is a row under its parent), or by the search. */
  #isHidden(task) {
    if (this.grouping?.hidden.has(task.id)) return true;
    if (!this.filter || this.kept.has(task.id)) return false;
    return this.grouping ? !this.grouping.shown.has(task.id) : !matches(task, this.filter);
  }

  /** Make a card stay shown while a filter is on (the card the user has just made must not vanish). */
  keepVisible(id) {
    this.kept.add(id);
    this.#refresh();
  }

  /** Apply the filter to every card and the lane counts again. `shown` counts the cards that match the query themselves, also a card the
   * Grouped view draws as a row. */
  refilter() {
    this.#refresh();
    let shown = 0;
    for (const [id, task] of this.tasks) {
      if (!this.filter || this.kept.has(id) || matches(task, this.filter)) shown += 1;
    }
    return { shown, total: this.cards.size };
  }

  /** Arrange the board for the view and the search: which cards are drawn in their lane, the accordions, the lines under the titles and the counts. */
  #refresh() {
    if (this.batching) return;
    const all = [...this.tasks.values()];
    this.grouping = this.grouped ? groupPlan(all, this.filter ? (task) => this.kept.has(task.id) || matches(task, this.filter) : null) : null;
    for (const [id, card] of this.cards) this.#showOrHide(card, this.tasks.get(id));
    this.#renderGroups();
    this.#updateCounts();
    this.#renderRelations();
  }

  #showOrHide(card, task) {
    const focused = document.activeElement === card; // a card that is hidden loses the focus at once: say so before it is gone
    card.hidden = Boolean(task && this.#isHidden(task));
    if (focused && card.hidden) this.onFocusLost?.();
  }

  /** Number of artifacts in a lane (the ones the Grouped view draws as rows included). */
  laneCount(status) {
    return this.lanes.get(status)?.list.children.length ?? 0;
  }

  /** Start renaming a lane in place (as clicking its name does). */
  editLaneName(status) {
    this.lanes.get(status)?.name.edit();
  }

  /**
   * Show the lanes the server sent ([{id, title, hue, style, meaning}], in board order): lanes that are
   * new get a section built from the server's own template, lanes that are gone disappear, titles,
   * labels and colours are updated. No reload.
   */
  setLanes(lanes) {
    const shown = new Map();
    for (const info of lanes) {
      const lane = this.lanes.get(info.id) ?? this.#adopt(this.laneTemplate.content.firstElementChild.cloneNode(true));
      if (!lane.section.isConnected) this.element.append(lane.section);
      this.#applyLane(lane, info);
      shown.set(info.id, lane);
    }
    for (const [status, lane] of this.lanes) if (!shown.has(status)) lane.section.remove();
    this.lanes = shown;
    for (const lane of shown.values()) lane.header.update({ shown: this.#shownFor(lane) }); // the id is known now
    this.collapsed = collapsedOf(lanes);
    // No memo.clear() here: what the lanes mean and each lane's style are in the key of every card (card-render-key.js), and a reconnect sets the same lanes again.
    this.#arrangeLanes();
    this.#applyCollapse();
    this.#sortChanged(); // a lane that was renamed or added is looked up by its name again
    for (const [id, card] of this.cards) this.#renderProgress(card, this.tasks.get(id)); // the check mark follows what the lanes mean (ADR-109)
    this.#refresh(); // the rows name the lane of their card
  }

  /** The lanes stand in the order of `this.lanes` (the server's order): a lane that moved is moved in the page, the others stay. */
  #arrangeLanes() {
    let at = this.element.firstElementChild;
    for (const { section } of this.lanes.values()) {
      if (section === at) at = at.nextElementSibling;
      else this.element.insertBefore(section, at);
    }
  }

  /** The lanes' statuses as they stand in the page now, left to right (what a drag of a lane made). */
  laneOrder() {
    return [...this.element.querySelectorAll(":scope > .lane")].map((section) => section.dataset.lane);
  }

  /** The reorder mode on or off: the board makes room for the handles above its lanes (CSS) and cards cannot be moved. */
  setReordering(on) {
    this.reordering = on;
    this.element.classList.toggle("board--reorder", on);
  }

  #adopt(section) {
    const nameEl = section.querySelector("[data-lane-name]");
    const lane = {
      section,
      list: section.querySelector(".lane__cards"),
      count: section.querySelector(".lane__count"),
      strip: section.querySelector("[data-lane-strip]"),
      header: new LaneHeader(section),
      id: null, // the lane's uuid, from the server's lanes (the settings of the header name a lane by it)
      title: nameEl.textContent.trim(),
      hue: section.dataset.laneHue,
      style: section.classList.contains("lane--finished") ? "finished" : "normal",
      meaning: null, // what the lane means (ADR-109): the lanes of the server say it
    };
    lane.name = new InlineName(nameEl, {
      label: t("dialog.lane_name"),
      maxLength: LANE_NAME_MAX_LENGTH,
      keepOpenOnError: true,
      onCommit: (title) => this.renameLane(section.dataset.lane, title),
    });
    return lane;
  }

  #applyLane(lane, { id = null, title, hue, style, meaning = null }) {
    const { section } = lane;
    Object.assign(lane, { id, title, hue: String(hue), style, meaning });
    section.classList.toggle("lane--finished", style === "finished");
    Object.assign(section.dataset, { lane: id, laneHue: String(hue) });
    section.setAttribute("aria-labelledby", `lane-${id}-title`);
    section.querySelector(".lane__title").id = `lane-${id}-title`;
    lane.name.setText(title);
    lane.name.element.title = title;
    lane.header.fit(); // the title changed: its room does too
    const add = section.querySelector("[data-create-task]");
    add.dataset.laneId = id;
    add.dataset.laneTitle = title;
    add.setAttribute("aria-label", t("tasks.board.add_artifact_title", { title }));
    section.querySelector("[data-lane-grip]")?.setAttribute("aria-label", t("lane.move_title", { title }));
    section.querySelector("[data-lane-menu]").setAttribute("aria-label", t("tasks.board.options_lane_title", { title }));
    lane.list.setAttribute("aria-label", t("tasks.board.lane_artifacts", { title }));
  }

  /** The lanes with what each means (`meaning`: backlog, in_progress, done or null, ADR-109): `{id, title, meaning}` in board order. */
  laneMeanings() {
    return this.statuses.map((id) => ({ id, title: this.laneTitle(id), meaning: this.lanes.get(id)?.meaning ?? null }));
  }

  /** The lanes as choices for a rule: `{id, title}` in board order. */
  laneChoices() {
    return this.statuses.map((id) => ({ id, title: this.laneTitle(id) }));
  }

  /** How a lane draws its cards: "normal" or "finished". */
  laneStyle(status) {
    return this.lanes.get(status)?.style ?? "normal";
  }

  /** Palette index of a lane (drives its colour via data-lane-hue). */
  laneHue(status) {
    return this.lanes.get(status)?.hue ?? "1";
  }

  /** Reconcile with the server: add/update everything listed, drop everything else. `request`: the list is already on its way (the start of the page
   * asks for it while the rest of the page is still being set up); a failed one is shown here like a failed load. */
  async load(request = null) {
    try {
      const tasks = await (request ?? this.loadTasks());
      const seen = new Set(tasks.map((t) => t.id));
      this.#batch(new Map(tasks.map((task) => [task.number, task.title])), () => {
        [...this.tasks.keys()].filter((id) => !seen.has(id)).forEach((id) => this.remove(id));
        tasks.forEach((task) => this.upsert(task));
      });
      this.#refresh();
      this.onChange?.();
      this.loaded = true;
      this.#clearError();
    } catch (error) {
      this.showError(error.message || t("tasks.board.artifacts_could_not_be_loaded"), { retry: true });
    } finally {
      this.#settled();
    }
  }

  /** Run `change` with `batching` on and the context of the render keys. `titles`: number to title as the cards will be once `change` is done. */
  #batch(titles, change) {
    this.batching = true;
    this.renderContext = {
      titleOf: (number) => titles.get(number),
      runOf: (id) => this.runs.get(id),
      locked: (id) => this.locked.has(id),
      laneStyle: (status) => this.laneStyle(status),
      lanes: JSON.stringify(this.laneMeanings().map(({ id, meaning }) => [id, meaning])),
      language: language(),
      marks: this.parts.marks,
    };
    try {
      change();
    } finally {
      this.batching = false;
      this.renderContext = null;
    }
  }

  /** An event of the live stream (`task.created`, `task.updated`, `task.moved`): applied with the others of its frame, one `#refresh()` for all. */
  queueUpsert(task) {
    this.feed.upsert(task);
  }

  /** A card is gone (deleted or archived): applied with the others of its frame. */
  queueRemove(id) {
    this.feed.remove(id);
  }

  /** The list is to be read again: once for the requests of a frame. */
  queueLoad() {
    this.feed.reload();
  }

  /** The events of one frame (board-feed.js): the cards are removed and drawn, the board is arranged ONCE, and the list is read when it was asked for. */
  #applyFeed({ upserts, removes, reload }) {
    if (upserts.length || removes.length) {
      const titles = new Map([...this.tasks.values()].map((task) => [task.number, task.title]));
      for (const id of removes) titles.delete(this.tasks.get(id)?.number);
      for (const task of upserts) titles.set(task.number, task.title);
      this.#batch(titles, () => {
        removes.forEach((id) => this.remove(id));
        upserts.forEach((task) => this.upsert(task));
      });
      this.#refresh();
      this.onChange?.();
    }
    if (reload) this.load();
  }

  /** The first answer of the cards is there (drawn, or failed and the alert offers a retry): the server's placeholders in the lanes are gone and the board is no longer busy. */
  #settled() {
    this.element.setAttribute("aria-busy", "false");
    this.element.querySelectorAll(".lane__loading").forEach((placeholder) => placeholder.remove());
  }

  /** Create the card, or update it (and move it between lanes) if it exists. */
  upsert(task) {
    const previous = this.tasks.get(task.id);
    if (task.watched == null && previous) task.watched = previous.watched; // only the list says it (ADR-149 addendum 1): one card or an event keeps what is known
    this.tasks.set(task.id, task);

    let card = this.cards.get(task.id);
    const isNew = !card;
    if (!card) {
      card = this.#createCard(task);
      this.cards.set(task.id, card);
    }
    if (this.batching) this.memo.render(task.id, renderKey(task, this.renderContext), () => this.#renderContent(card, task)); // a resume or a frame of events draws a card only when what its render reads changed
    else {
      this.feed.settle(task.id); // the answer of the server or the user's own change is newer than an event still waiting for its frame
      this.#renderContent(card, task);
      this.memo.forget(task.id);
    }

    const moved = isNew || previous.lane_id !== task.lane_id || previous.position !== task.position || Boolean(previous.pinned) !== Boolean(task.pinned) || this.isSorted(task.lane_id);
    // A card that is being dragged is positioned by the drag, not by incoming data.
    if (moved && !card.classList.contains("task-card--placeholder")) {
      this.#place(card, task);
      if (isNew && this.loaded) card.classList.add("task-card--new");
    }
    this.#refresh();
    if (!this.batching) this.onChange?.();
    return card;
  }

  remove(id) {
    if (!this.batching) this.feed.settle(id);
    this.memo.forget(id);
    this.cards.get(id)?.remove();
    this.cards.delete(id);
    this.tasks.delete(id);
    this.kept.delete(id);
    this.#refresh();
    if (!this.batching) this.onChange?.();
  }

  /** The parent as the dialogs and the card name it: "#15 Title" (null: none). */
  parentLabel(task) {
    const parent = this.parentOf(task);
    return parent ? rowLabel(parent) : null;
  }

  /** Parent task data of a task, or null. */
  parentOf(task) {
    return task?.parent_id ? (this.tasks.get(task.parent_id) ?? null) : null;
  }

  byNumber(number) {
    for (const t of this.tasks.values()) if (t.number === number) return t;
    return undefined;
  }

  childCount(id) {
    let n = 0;
    for (const t of this.tasks.values()) if (t.parent_id === id) n += 1;
    return n;
  }

  /** The task itself and everything below it (a task must not become a child of these). */
  descendantIds(id) {
    const found = new Set();
    const queue = [id];
    while (queue.length) {
      const current = queue.pop();
      for (const t of this.tasks.values()) {
        if (t.parent_id === current && !found.has(t.id)) {
          found.add(t.id);
          queue.push(t.id);
        }
      }
    }
    return found;
  }

  /** All tasks in the order they appear on screen (lane by lane, top to bottom). */
  inBoardOrder() {
    return this.statuses.flatMap((status) =>
      [...this.lanes.get(status).list.children].map((card) => this.taskOf(card)).filter(Boolean),
    );
  }

  /** Sort key for a task dropped between two neighbours (either may be null). */
  static positionBetween(prev, next) {
    if (prev && next) return (prev.position + next.position) / 2;
    if (next) return next.position - 1;
    if (prev) return prev.position + 1;
    return 0;
  }

  /** Sort key for a card that sits at its desired spot in the DOM. */
  positionAround(card) {
    // a neighbour of the other block (pinned / unpinned) does not count: positions are only compared inside a block (ADR-108)
    return pinBetween(this.taskOf(card.previousElementSibling), this.taskOf(card.nextElementSibling), Boolean(this.taskOf(card)?.pinned));
  }

  /** Sort key for a card moved into a lane without a place of its own: a pinned card at the end of the pinned block, an unpinned one at the top of
   * the unpinned part (what the server does, ADR-108). */
  landingPosition(status, task) {
    const others = [...this.tasks.values()].filter((other) => other.lane_id === status && other.id !== task.id);
    return landingPosition(others, Boolean(task.pinned));
  }

  /** Sort key that puts a task at the top of a lane. */
  topPosition(status) {
    const first = this.taskOf(this.lanes.get(status)?.list.firstElementChild);
    return first ? first.position - 1 : 0;
  }

  /** Task data for a card element (or null). */
  taskOf(card) {
    return this.tasks.get(card?.dataset.taskId) ?? null;
  }

  /** Screen-reader announcement (moves, deletions). */
  announce(message) {
    if (!this.liveRegion) return;
    this.liveRegion.textContent = "";
    // A changed text node is what triggers the announcement. (setTimeout, not
    // requestAnimationFrame: frames are paused in background tabs.)
    window.setTimeout(() => (this.liveRegion.textContent = message), 50);
  }

  /**
   * @param {string} message
   * @param {{retry?: boolean, sticky?: boolean}} options retry: offer the "Retry" button (load errors);
   *   sticky: keep it (the others disappear by themselves)
   */
  showError(message, { retry = false, sticky = false } = {}) {
    this.alert.show(message, { retry, autoHide: retry || sticky ? 0 : 6000 });
  }

  #clearError() {
    this.alert.hide();
  }

  #createCard(task) {
    const card = this.template.content.firstElementChild.cloneNode(true);
    card.dataset.taskId = task.id;
    return card;
  }

  /** Show the state of the artifact's run on its card (null: none). */
  setRun(taskId, run) {
    if (run) this.runs.set(taskId, run);
    else this.runs.delete(taskId);
    const card = this.cards.get(taskId);
    if (card) this.#renderRun(card, taskId);
    this.#renderGroupOf(taskId); // the row of a card drawn under its parent shows the run
  }

  /** A card that is being processed cannot be moved or deleted by the user. */
  setLocked(taskId, locked) {
    if (locked) this.locked.add(taskId);
    else this.locked.delete(taskId);
    const card = this.cards.get(taskId);
    if (card) this.#renderRun(card, taskId);
    this.#renderGroupOf(taskId);
    const status = this.tasks.get(taskId)?.lane_id;
    const rule = status ? this.#sortFor(status) : null;
    if (rule?.usesRunning) this.#resort(this.lanes.get(status), rule.compare); // a lane sorted by "Running now" follows the runs live
  }

  #renderRun(card, taskId) {
    const run = this.runs.get(taskId);
    const line = card.querySelector(".task-card__run");
    line.textContent = run ? `${run.stage_name ?? run.pipeline_name} · ${run.status}` : "";
    line.hidden = !run;
    line.dataset.status = run?.status ?? "";
    const locked = this.locked.has(taskId);
    card.classList.toggle("task-card--locked", locked);
    const bin = card.querySelector("[data-delete-task]");
    if (bin) bin.disabled = locked;
    this.#renderProgress(card, this.tasks.get(taskId)); // the check mark cannot be used while a run works on the card
  }

  /** The progress of a parent (a bar and "3 of 5") and the check mark that moves it into a done lane (ADR-109); hidden for a card without children. */
  #renderProgress(card, task) {
    const row = card.querySelector("[data-progress]");
    if (!row || !task) return;
    const progress = progressOf(task);
    row.hidden = !progress;
    if (!progress) return;
    const places = placesText(task, {
      inLane: (count, lane) => t("tasks.board.children_in_lane", { count, lane }),
      archived: (count) => t("tasks.board.children_archived", { count }),
    });
    const sentence = t("tasks.board.progress_label", { done: progress.done, total: progress.total });
    const label = places ? t("tasks.board.progress_places", { progress: sentence, places }) : sentence; // read out too, so the tooltip is not the only way to know
    const bar = row.querySelector("[data-progress-bar]");
    setProgress(bar, progress.done, progress.total, label);
    bar.title = label; // the tooltip of the bar: where the children stand
    const text = row.querySelector("[data-progress-text]");
    text.textContent = t("tasks.board.progress", { done: progress.done, total: progress.total });
    const shown = shownIn(this.progressMode);
    row.dataset.mode = progressMode(this.progressMode);
    bar.hidden = !shown.bar;
    text.classList.toggle("visually-hidden", !shown.number); // bar only: the number stays for a screen reader (the bar's label says it too)
    if (!shown.bar) text.title = label;
    const check = closeCheck(task, this.laneMeanings(), { locked: this.locked.has(task.id) });
    const button = row.querySelector("[data-done-task]");
    button.hidden = !check.visible;
    button.disabled = check.blocked !== null;
    button.setAttribute("aria-label", t("tasks.board.mark_done_title", { title: task.title }));
    button.title = check.blocked ? t("tasks.board.mark_done_blocked") : t("tasks.board.mark_done");
  }

  #renderContent(card, task) {
    this.#renderRun(card, task.id);
    this.#renderProgress(card, task);
    card.querySelector(".task-card__title").textContent = task.title;
    this.#renderChips(card, task);
    if (this.parts.marks) applyMarks(card, task.marks);
    const body = card.querySelector(".task-card__body");

    const segments = previewSegments(task); // marked while the personal setting says so
    body.replaceChildren(renderBody(cardPreview(task), this.findByNumber, { segments, plain: true, links: Boolean(segments) })); // the first words as plain lines: bold, italic, strikethrough and code stay, block marks (#, >, bullets, fences, table pipes) and links are not drawn (ADR-077)
    body.hidden = !body.textContent;

    card.querySelector("[data-delete-task]")?.setAttribute("aria-label", t("tasks.board.delete_artifact_title", { title: task.title }));
    const actions = this.#renderActions(card, task);
    this.#renderIcons(card, task, actions); // the small pin of a pinned card and the watch icon: a click on one is handled in main.js
    card.classList.toggle("task-card--pinned", Boolean(task.pinned));
  }

  /** Insert into the lane keeping the server's order: position, then newest first, then id. */
  #place(card, task) {
    const list = this.lanes.get(task.lane_id)?.list;
    if (!list) return;
    const before = [...list.children].find((other) => {
      const o = this.tasks.get(other.dataset.taskId);
      return o && o.id !== task.id && this.#compare(task, o) < 0;
    });
    list.insertBefore(card, before ?? null);
  }

  #compare(a, b) {
    if (a.lane_id === b.lane_id && Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1; // the pinned block comes first, whatever the order
    const rule = a.lane_id === b.lane_id ? this.#sortFor(a.lane_id) : null;
    if (rule) return rule.compare(a, b);
    if (a.position !== b.position) return a.position < b.position ? -1 : 1;
    if (a.created_at !== b.created_at) return a.created_at > b.created_at ? -1 : 1;
    return a.id < b.id ? -1 : 1;
  }

  /** Show "Parent: #15 …" and, in the classic view, the number of children on the cards (they depend on other tasks). In the grouped view the
   * accordion says how many children a card has. */
  #renderRelations() {
    const children = new Map();
    for (const t of this.tasks.values()) {
      if (t.parent_id) children.set(t.parent_id, (children.get(t.parent_id) ?? 0) + 1);
    }
    for (const [id, card] of this.cards) {
      const task = this.tasks.get(id);
      const parent = this.parentOf(task);
      const n = children.get(id) ?? 0;
      const archived = this.grouped ? 0 : archivedCount(task); // the grouped view has them as the last row of the accordion
      const parts = [];
      if (parent) parts.push(document.createTextNode(t("tasks.board.parent_title", { title: rowLabel(parent) })));
      if (n && !this.grouped) parts.push(document.createTextNode(`${n} sub-artifact${n === 1 ? "" : "s"}`));
      if (archived) {
        const link = document.createElement("button");
        link.type = "button";
        link.className = "task-card__archived-link";
        link.dataset.archivedLink = "";
        link.textContent = t("tasks.board.meta_archived", { count: archived });
        link.setAttribute("aria-label", t("tasks.board.group_archived_label", { count: archived }));
        parts.push(link);
      }
      const meta = card.querySelector(".task-card__meta");
      const nodes = [];
      parts.forEach((part, index) => nodes.push(...(index ? [document.createTextNode(" · "), part] : [part])));
      meta.replaceChildren(...nodes);
      meta.hidden = parts.length === 0;
    }
  }

  /** The accordion of every card that has children (the grouped view) or none (the classic view). */
  #renderGroups() {
    for (const [id, card] of this.cards) this.#renderGroup(card, id);
  }

  /** The accordion of the parent of a card (its row changed). */
  #renderGroupOf(taskId) {
    const rootId = this.grouping?.root.get(taskId); // the accordion is drawn by the card in the lane, whatever level the row is on (ADR-095 add.6)
    const card = rootId && rootId !== taskId ? this.cards.get(rootId) : null;
    if (card) this.#renderGroup(card, rootId);
  }

  #renderGroup(card, id) {
    const group = card.querySelector("[data-group]");
    if (!group) return;
    const task = this.tasks.get(id);
    const children = this.grouping?.children.get(id) ?? [];
    group.hidden = !this.grouping || !task || this.grouping.hidden.has(id) || !hasAccordion(task, children); // a card that is a row has its accordion nested in its row
    if (group.hidden) {
      const stale = group.querySelector("[data-group-list]");
      if (stale?.firstChild) stale.replaceChildren();
      return;
    }
    const rows = this.grouping.rows.get(id) ?? [];
    const open = isOpen(this.openGroups, id, Boolean(this.filter), rows.length, this.groupsOpen);
    const toggle = group.querySelector("[data-group-toggle]");
    const list = group.querySelector("[data-group-list]");
    toggle.setAttribute("aria-expanded", String(open));
    const total = childCount(task, children); // the archived children count too: with all of them archived there are no rows, but there are children
    const label = t("tasks.board.group_toggle", { count: total });
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
    group.querySelector("[data-group-count]").textContent = this.filter ? `${rows.length}/${total}` : String(total);
    list.hidden = !open;
    this.#groupTools(group, id);
    if (!open) {
      list.replaceChildren();
      this.groupTools.get(id)?.set("expand", false); // closed: the accordion itself is the way to the children
      return;
    }
    const focused = document.activeElement?.closest?.("[data-group-row]")?.dataset.groupRow; // a row that is drawn again keeps the focus
    const scrolled = list.scrollTop;
    list.replaceChildren(...this.#groupNodes(task, rows));
    list.scrollTop = scrolled;
    if (focused) list.querySelector(`[data-group-row="${CSS.escape(focused)}"]`)?.focus();
    this.#fitList(list);
    this.listWatch?.observe(list);
    this.#syncExpand(list);
  }

  /** The nodes of one accordion level: a row per child (with the nested accordion of that child under it when it has children), the archive row last
   * (drawn by group-nodes.js, which the window with all the children of a card uses as well, ADR-095 add.6). */
  #groupNodes(parent, rows) {
    return groupNodes(parent, rows, {
      searching: Boolean(this.filter),
      kidsOf: (id) => this.grouping.children.get(id) ?? [],
      rowsOf: (id) => this.grouping.rows.get(id) ?? [],
      isOpen: (id, rowCount) => isOpen(this.openGroups, id, Boolean(this.filter), rowCount, this.groupsOpen), // open or closed is kept per card like the accordions of the cards in the lanes
      row: (task) => this.#groupRow(task),
      archivedRow: (task, count) => this.#archivedRow(task, count),
    });
  }

  /** The head row of an accordion has its icon list (made once): the expand control that opens the window with all the children. */
  #groupTools(group, id) {
    if (this.groupTools.get(id)?.row?.isConnected) return;
    const row = group.querySelector("[data-group-tools]");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "icon-button icon-button--quiet icon-button--xs task-card__group-expand";
    button.dataset.groupExpand = "";
    button.append(icon("expand"));
    button.addEventListener("pointerdown", (event) => event.stopPropagation()); // not the start of a drag of the card
    const list = new IconList(row, GROUP_TOOLS);
    list.add({ key: "expand", element: button, label: t("tasks.board.group_expand") });
    this.groupTools.set(id, list);
  }

  /** The list is as high as three of its rows (and the gaps), not as a number of pixels: it scrolls from the fourth row on at any font size. */
  #fitList(list) {
    const first = list.firstElementChild;
    const height = first?.getBoundingClientRect().height ?? 0;
    if (!height) return; // not laid out now (the card is hidden by the search): the last measure, or the CSS fallback, stands
    const gap = parseFloat(getComputedStyle(list).rowGap) || 0;
    list.style.setProperty("--group-list-max", `${listHeight(height, gap, GROUP_ROWS)}px`);
  }

  /** Show the expand control while the accordion is open and its list has a scrollbar (the "+N archived" row is a row of the list). */
  #syncExpand(list) {
    const card = list.closest(".task-card");
    const tools = card && this.groupTools.get(card.dataset.taskId);
    if (!tools) return;
    const open = !list.hidden;
    tools.set("expand", showGroupExpand({ open, scrolls: open && isScrollable(list.scrollHeight, list.clientHeight) }));
  }

  /** What a row of the board says about the run of its card: its state (a span for a row), or null when it has none. */
  runNote(task) {
    const run = this.runs.get(task.id);
    if (!run) return null;
    const note = document.createElement("span");
    note.className = "long-row__run";
    note.dataset.status = run.status;
    note.textContent = run.status;
    note.title = `${run.stage_name ?? run.pipeline_name} · ${run.status}`;
    return note;
  }

  /** The children of a card that are on the board now. */
  childrenOf(parentId) {
    return [...this.tasks.values()].filter((task) => task.parent_id === parentId);
  }

  /** The last row of an accordion: "+N archived", which opens the list of the archived children of the card (a long row, quiet and dashed). */
  #archivedRow(task, count) {
    return longRow({
      title: t("tasks.board.group_archived", { count }),
      label: t("tasks.board.group_archived_label", { count }),
      muted: true,
      bordered: true,
      data: { archivedRow: task.id },
    });
  }

  /** One row of an accordion, the long row of the lists (components/long-row.js): the title, the number, the lane of the card and the state of its run. */
  #groupRow(task) {
    const row = longRow({
      title: task.title,
      number: task.number,
      lane: this.laneTitle(task.lane_id),
      laneHue: this.laneHue(task.lane_id),
      note: this.runNote(task),
      bordered: true,
      data: { groupRow: task.id },
    });
    if (this.grouping?.hits.has(task.id)) row.dataset.searchHit = ""; // the card the search found, among the cards that only lead to it
    return row;
  }

  /** A click on the toggle of an accordion or on one of its rows (not on the card around them). */
  #groupClick(event) {
    const toggle = event.target.closest("[data-group-toggle]");
    const row = event.target.closest("[data-group-row]");
    const archived = event.target.closest("[data-archived-row], [data-archived-link]");
    const expand = event.target.closest("[data-group-expand], [data-nest-expand]");
    const nest = event.target.closest("[data-nest-toggle]");
    if (!toggle && !row && !archived && !expand && !nest) return;
    event.stopImmediatePropagation(); // the card around it would open as well
    if (archived || expand) {
      const owner = archived?.dataset.archivedRow ?? expand?.dataset.nestExpand ?? (archived ?? expand).closest(".task-card")?.dataset.taskId; // a nested row names its card itself
      const task = this.tasks.get(owner);
      if (task) this.onOpenChildren?.(task, { focus: archived ? "archived" : "active" });
      return;
    }
    if (nest) {
      const rootId = nest.closest(".task-card")?.dataset.taskId;
      const id = nest.dataset.nestToggle;
      this.openGroups.set(id, !isOpen(this.openGroups, id, false, 0, this.groupsOpen));
      writeStorage(KEYS.boardGroups, writeOpen(this.openGroups));
      if (rootId) this.#renderGroup(this.cards.get(rootId), rootId);
      return;
    }
    if (row) {
      const task = this.tasks.get(row.dataset.groupRow);
      if (task) this.onOpenRow?.(task);
      return;
    }
    const id = toggle.closest(".task-card")?.dataset.taskId;
    if (!id) return;
    const now = isOpen(this.openGroups, id, false, 0, this.groupsOpen);
    this.openGroups.set(id, !now);
    writeStorage(KEYS.boardGroups, writeOpen(this.openGroups));
    this.#renderGroup(this.cards.get(id), id);
  }

  #updateCounts() {
    this.#renderStrips();
    const inAccordions = (status) => (this.grouping ? laneGrouped([...this.tasks.values()], this.grouping.hidden, status) : 0);
    this.lanes.forEach((lane, status) => {
      const { section, list, count } = lane;
      const total = [...list.children].filter((card) => !this.grouping?.hidden.has(card.dataset.taskId)).length; // the cards the lane draws
      const grouped = inAccordions(status);
      const note = grouped ? t("board.grouped.lane_count", { count: grouped }) : "";
      if (!this.filter) {
        count.textContent = String(total);
        lane.header.setCount(count.textContent);
        count.setAttribute("aria-label", [tn("count.artifact", total), note].filter(Boolean).join(", "));
        if (note) count.title = note;
        else count.removeAttribute("title");
        section.querySelector("[data-lane-nomatch]")?.setAttribute("hidden", "");
        section.classList.remove("lane--nomatch");
        return;
      }
      const shown = [...list.children].filter((card) => !card.hidden).length; // while a search is on the badge says how many of the lane match
      count.textContent = `${shown}/${total}`;
      lane.header.setCount(count.textContent);
      const text = [t("board.search.lane_count", { shown, total }), note].filter(Boolean).join(", ");
      count.setAttribute("aria-label", text);
      count.title = text;
      const none = section.querySelector("[data-lane-nomatch]");
      const empty = total > 0 && shown === 0;
      if (none) none.hidden = !empty;
      section.classList.toggle("lane--nomatch", empty);
    });
  }
}
