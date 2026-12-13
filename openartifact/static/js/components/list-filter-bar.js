/* The bar above a list that is filtered and ordered on the server (ADR-176 addendum 1): the search, the filter button with its panel
 * (`PopoverPanel`, the pattern of the executions' filters, ADR-028), the number of chosen filters on it, "Reset", and the order. Every value
 * lives in the page's address (`list-filter-model.js`), so Back, Forward, a reload and a link keep them; a change says the query for the
 * server (`onChange(state, query)`). The filters are DATA: a list names them, the bar draws each by its kind.
 *
 *   const bar = new ListFilterBar(host, {
 *     name: "agents", label: "Filter the agents", placeholder: "Search agents",
 *     filters: [{key: "tag", kind: "multi", label: "Tags", search: true, caseless: true, max: 20, maxLength: 32, options: [{value, label, count?}],
 *                placeholder?, emptyText?, noneText?},
 *               {key: "status", kind: "choice", label: "Status", allLabel: "All", options: [{value: "published", label: "Published"}, ...]}],
 *     sorts: [{value: "name", label: "Name A–Z"}, ...], defaultSort: "name",
 *     onChange: (state, query) => load(query),
 *   });
 *   bar.query               // URLSearchParams for the API: q, every tag, status, sort
 *   bar.setOptions("tag", options)   // the choices of a multi filter came or changed (a pool of tags)
 *   bar.clickValue("tag", "GitHub")  // a tag in a row: exactly this tag; again: off
 *   bar.values("tag")       // what is chosen (a row draws its tag pressed)
 *
 * The kinds: `multi` (a list to tick, `checklist.js`, with a search when `search`; several values are combined by AND on the server, each a
 * repeated parameter) and `choice` (toggle chips: one value or none, "All"). A choice's allowed values are its options; a multi filter
 * without `values` keeps any value (a tag from a link that is gone: the server answers an empty list). `managementFilterBar()` below is the
 * bar of the four management pages.
 *
 * More kinds (the archive, card #586, ADR-180; list-filter-model.js has their rules):
 *   {key: "lane", kind: "choice", dynamic: true, options: []}   // chips whose options come later (`setOptions`): any value is kept until then
 *   {key: "pipeline", kind: "select", options}                   // one value of a long list: a select with "All" first
 *   {key: "stage", kind: "select", dependsOn: {key: "pipeline", except: ["none"]}, load: (pipeline) => Promise<[{value, label}]>}
 *                                                                // greyed until a pipeline is chosen; its options are loaded for that pipeline
 *   {key: "period", kind: "period", presets: {"1d": 86400}, since: "archived_since", until: "archived_until", options: [{value: "1d", label}]}
 *                                                                // the chips of the presets and "Custom" with two days, from and to
 * `prefix` puts the names in the address behind a prefix (`archive.q`), for a list that shares the address of its page. */
import { Checklist } from "./checklist.js";
import { icon } from "./icons.js";
import { PopoverPanel } from "./popover-panel.js";
import { activeCount, cleared, dependencyMet, fromSearch, isActive, managementConfig, MANAGEMENT_FILTERS, normalize, onlyValue, periodRange, rangeValue, sameState, STANDARD_SORTS, toggleValue, toQuery, toSearch, withValues } from "./list-filter-model.js";
import { tagPool } from "./page-tags.js";
import { followRenames } from "./page-tags-model.js";
import { t } from "../i18n.js";

const TYPING_MS = 300;
/** The value of the "Custom" chip of a period (never a value of the filter: a range has two dots). */
const CUSTOM = "custom";

const make = (tag, className = "", text = null) => {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
};
const fold = (text) => String(text).toUpperCase().toLowerCase();

export class ListFilterBar {
  /**
   * @param {HTMLElement} host where the bar goes
   * @param {object} options see the head of the file; `url: false` keeps the values out of the address (a list in a window)
   */
  constructor(host, { name, label, placeholder = t("components.management.search"), filters, sorts, defaultSort = sorts[0]?.value, url = true, prefix = "", onChange = () => {} }) {
    this.name = name;
    this.filters = filters;
    this.url = url;
    this.onChange = onChange;
    this.config = {
      filters: filters.map((f) => ({ ...f, values: f.kind === "choice" && !f.dynamic ? (f.values ?? f.options.map((o) => o.value)) : f.values })),
      sorts: sorts.map((s) => s.value),
      defaultSort,
      prefix,
    };
    this.loaded = {}; // the value of its filter each dependent select last loaded its options for
    this.options = Object.fromEntries(filters.map((f) => [f.key, f.options ?? []]));
    // `url` may be a function: whether the address is the list's NOW (the archive shares the board's page and writes only while it is shown)
    this.inAddress = typeof url === "function" ? url : () => url;
    this.state = url ? fromSearch(this.config, window.location.search) : normalize(this.config);
    this.timer = null;

    this.el = make("div", "lf");
    this.el.dataset.listFilter = name;
    this.el.setAttribute("role", "search");
    this.el.setAttribute("aria-label", label);
    const searchBox = make("label", "mg-search");
    this.search = Object.assign(make("input", "field__control"), { type: "search", placeholder, autocomplete: "off" });
    this.search.setAttribute("aria-label", placeholder);
    this.search.addEventListener("input", () => {
      window.clearTimeout(this.timer);
      this.timer = window.setTimeout(() => this.#typed(), TYPING_MS);
    });
    this.search.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.#typed();
      }
    });
    searchBox.append(icon("search"), this.search);
    this.#fitPlaceholder(searchBox, placeholder);

    const anchor = make("span", "popover-anchor lf__anchor");
    this.toggle = make("button", "button button--ghost button--sm lf__toggle");
    this.toggle.type = "button";
    this.toggle.dataset.filtersToggle = "";
    this.toggle.setAttribute("aria-haspopup", "dialog");
    this.count = make("span", "lf__count");
    this.count.dataset.filtersActive = "";
    this.toggle.append(icon("filter"), make("span", "", t("components.management.filter")), this.count);
    this.panel = make("div", `popover-panel lf__panel${filters.length > 3 ? " lf__panel--wide" : ""}`);
    this.panel.dataset.filtersPanel = "";
    this.panel.hidden = true;
    this.panel.setAttribute("aria-label", t("components.list_filter.panel", { label }));
    this.sections = Object.fromEntries(filters.map((f) => [f.key, this.#section(f)]));
    const actions = make("div", "lf__actions");
    this.panelReset = make("button", "button button--ghost button--sm", t("components.list_filter.reset"));
    this.panelReset.type = "button";
    this.panelReset.dataset.filtersReset = "";
    this.panelReset.addEventListener("click", () => this.reset());
    actions.append(this.panelReset);
    this.panel.append(...Object.values(this.sections).map((s) => s.el), actions);
    anchor.append(this.toggle, this.panel);
    this.popover = new PopoverPanel({
      trigger: this.toggle,
      panel: this.panel,
      onOpen: () => {
        this.#keepInWindow();
        this.sections[filters[0]?.key]?.focus?.();
      },
    });

    this.sort = make("select", "field__control mg-sort");
    this.sort.setAttribute("aria-label", t("components.management.sort"));
    this.sort.dataset.listSort = "";
    for (const sort of sorts) this.sort.append(new Option(sort.label, sort.value));
    this.sort.addEventListener("change", () => this.#apply({ ...this.state, sort: this.sort.value }));

    this.barReset = make("button", "button button--ghost button--sm lf__reset", t("components.list_filter.reset"));
    this.barReset.type = "button";
    this.barReset.dataset.listReset = "";
    this.barReset.addEventListener("click", () => this.reset());

    this.el.append(searchBox, anchor, this.sort, this.barReset);
    host.append(this.el);
    if (url) window.addEventListener("popstate", () => this.inAddress() && this.#apply(fromSearch(this.config, window.location.search), { history: false }));
    this.#show();
  }

  /** The query for the API: the search, every value of every filter (repeated) and the order. */
  get query() {
    return toQuery(this.config, this.state);
  }

  /** The values chosen in one filter. */
  values(key) {
    return [...(this.state.values[key] ?? [])];
  }

  /** The number of chosen filter values (what the filter button shows). */
  get activeCount() {
    return activeCount(this.config, this.state);
  }

  /** The choices of a filter came or changed (the pool of tags was loaded or a tag was made, renamed or deleted). */
  setOptions(key, options) {
    this.options[key] = options;
    this.sections[key]?.draw();
  }

  /** A click on a value in the list itself (a tag in a row): the filter is exactly that value; a second click takes it off. */
  clickValue(key, value) {
    this.#apply(onlyValue(this.config, this.state, key, value));
  }

  /** No search and no filter (the order stays). */
  reset() {
    this.#apply(cleared(this.config, this.state));
  }

  /** Take a state from the page (it came from elsewhere); `history: false` leaves the address alone, `replace` changes its entry. */
  setState(state, { history = true, replace = false, notify = true } = {}) {
    this.#apply(normalize(this.config, state), { history, replace, notify });
  }

  /** Take the state the address holds (the page showed the list again from its address: Back, a reload). */
  readAddress({ notify = true } = {}) {
    this.#apply(fromSearch(this.config, window.location.search), { history: false, notify });
  }

  /** The address `search` with this list's state written into it (the parameters of others stay). */
  addressFor(search) {
    return toSearch(this.config, this.state, search);
  }

  /** The width of the whole placeholder in the field's font, for a page that keeps the search from getting narrower than it
   * (management.css, `--lf-placeholder`). Measured once the bar is on the page and again when the fonts have loaded. */
  #fitPlaceholder(box, placeholder) {
    const measure = () => {
      if (!this.search.isConnected) return;
      const style = getComputedStyle(this.search);
      const pen = document.createElement("canvas").getContext("2d");
      if (!pen) return;
      pen.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      box.style.setProperty("--lf-placeholder", `${Math.ceil(pen.measureText(placeholder).width)}px`);
    };
    window.requestAnimationFrame(measure);
    document.fonts?.ready.then(measure);
  }

  /** The panel opens under the filter button towards the right; when that runs past the window (a wide panel of two columns on a narrow
   * screen), it moves left by what is missing, never past the left edge. */
  #keepInWindow() {
    const margin = 8;
    this.panel.style.left = "";
    const box = this.panel.getBoundingClientRect();
    const over = box.right - (document.documentElement.clientWidth - margin);
    const shift = Math.min(over, box.left - margin);
    if (shift > 0) this.panel.style.left = `${-shift}px`;
  }

  // ── the sections of the panel, one per filter, by kind ──

  #section(filter) {
    const el = make("section", "lf__section");
    el.dataset.filterKey = filter.key;
    const heading = make("h3", "lf__heading", filter.label);
    heading.id = `lf-${this.name}-${filter.key}`;
    el.append(heading);
    if (filter.kind === "multi") {
      const list = new Checklist(el, {
        label: filter.label,
        search: Boolean(filter.search),
        placeholder: filter.placeholder ?? "",
        emptyText: filter.emptyText ?? "",
        noneText: filter.noneText ?? "",
        onToggle: (value) => this.#apply(toggleValue(this.config, this.state, filter.key, value)),
      });
      const draw = () => {
        const chosen = this.state.values[filter.key];
        const known = this.options[filter.key];
        const missing = chosen.filter((v) => !known.some((o) => (filter.caseless ? fold(o.value) === fold(v) : o.value === v)));
        const has = (v) => chosen.some((c) => (filter.caseless ? fold(c) === fold(v) : c === v));
        list.setItems([...missing.map((v) => ({ value: v, label: v, checked: true })), ...known.map((o) => ({ value: o.value, label: o.label, checked: has(o.value), count: o.count ?? null }))]);
      };
      return { el, draw, focus: () => list.focus() };
    }
    if (filter.kind === "select") return this.#selectSection(filter, el, heading);
    const group = make("div", "lf__choices");
    group.setAttribute("role", "group");
    group.setAttribute("aria-labelledby", heading.id);
    el.append(group);
    const period = filter.kind === "period" ? this.#customRange(filter, el) : null;
    const draw = () => {
      const chosen = this.state.values[filter.key][0] ?? null;
      const custom = period && chosen !== null && periodRange(chosen) !== null;
      const chip = (value, text) => {
        const button = make("button", "chip-button", text);
        button.type = "button";
        button.dataset.choice = value ?? "";
        const isCustom = Boolean(period) && value === CUSTOM;
        button.setAttribute("aria-pressed", String(isCustom ? custom || period.open : value === chosen && !(value === null && period?.open)));
        button.addEventListener("click", () => {
          if (isCustom) return period.toggle();
          if (period) period.close();
          this.#apply(withValues(this.config, this.state, filter.key, value === null ? [] : [value]));
        });
        return button;
      };
      const at = group.contains(document.activeElement) ? document.activeElement.dataset.choice : null;
      const known = this.options[filter.key] ?? [];
      // a value of the address whose option is not there (yet): shown as it is, so the chosen one is never invisible
      const missing = chosen !== null && !custom && !known.some((o) => o.value === chosen) ? [{ value: chosen, label: chosen }] : [];
      group.replaceChildren(
        chip(null, filter.allLabel ?? t("components.list_filter.all")),
        ...[...known, ...missing].map((o) => chip(o.value, o.label)),
        ...(period ? [chip(CUSTOM, t("components.list_filter.custom_period"))] : []),
      );
      period?.draw(custom ? periodRange(chosen) : null);
      if (at !== null) group.querySelector(`[data-choice="${CSS.escape(at)}"]`)?.focus();
    };
    return { el, draw, focus: () => group.querySelector("button")?.focus() };
  }

  /** A filter of one value from a long list: a select with "All" first. A filter that depends on another (`dependsOn`) is greyed until that
   * one has a value, and loads its options for it (`load`). */
  #selectSection(filter, el, heading) {
    const select = make("select", "field__control lf__select");
    select.setAttribute("aria-labelledby", heading.id);
    select.dataset.filterSelect = filter.key;
    select.addEventListener("change", () => this.#apply(withValues(this.config, this.state, filter.key, select.value ? [select.value] : [])));
    el.append(select);
    let drawn = null;
    const draw = () => {
      const chosen = this.state.values[filter.key][0] ?? "";
      const met = dependencyMet(this.config, this.state.values, filter);
      if (filter.dependsOn && filter.load) this.#loadFor(filter, met ? this.state.values[filter.dependsOn.key][0] : null);
      const known = met ? (this.options[filter.key] ?? []) : [];
      const missing = chosen && !known.some((o) => o.value === chosen) ? [{ value: chosen, label: chosen }] : [];
      const entries = [{ value: "", label: filter.allLabel ?? t("components.list_filter.all") }, ...missing, ...known];
      const signature = entries.map((o) => `${o.value}\t${o.label}`).join("\n");
      if (signature !== drawn) {
        select.replaceChildren(...entries.map((o) => new Option(o.label, o.value)));
        drawn = signature;
      }
      select.value = chosen;
      select.disabled = !met;
      select.title = met ? "" : (filter.waitText ?? "");
    };
    return { el, draw, focus: () => select.focus() };
  }

  /** The options of a dependent select for the value of its filter (null: none), loaded once per value; an older answer is dropped. */
  #loadFor(filter, value) {
    if (this.loaded[filter.key] === value) return;
    this.loaded[filter.key] = value;
    if (value === null) return;
    filter
      .load(value)
      .then((options) => {
        if (this.loaded[filter.key] === value) this.setOptions(filter.key, options);
      })
      .catch(() => {}); // without its options the select still keeps the value of the address
  }

  /** The "Custom" part of a period: two days, from and to (either may stay empty); a change sets the range at once. */
  #customRange(filter, el) {
    const box = make("div", "lf__range");
    box.dataset.customRange = filter.key;
    const day = (text) => {
      const field = make("label", "lf__day");
      const input = Object.assign(make("input", "field__control"), { type: "date" });
      field.append(make("span", "", text), input);
      box.append(field);
      return input;
    };
    const from = day(t("components.list_filter.period_from"));
    const to = day(t("components.list_filter.period_to"));
    const state = { open: false };
    const change = () => {
      const value = rangeValue(from.value, to.value);
      if (value && !periodRange(value)) {
        to.setCustomValidity(t("components.list_filter.period_order"));
        to.reportValidity();
        return;
      }
      to.setCustomValidity("");
      this.#apply(withValues(this.config, this.state, filter.key, value ? [value] : []));
    };
    from.addEventListener("change", change);
    to.addEventListener("change", change);
    el.append(box);
    return Object.assign(state, {
      toggle: () => {
        state.open = !state.open;
        if (!state.open && periodRange(this.state.values[filter.key][0] ?? "")) this.#apply(withValues(this.config, this.state, filter.key, []));
        else this.#show();
        if (state.open) from.focus();
      },
      close: () => {
        state.open = false;
      },
      draw: (range) => {
        if (range) state.open = true;
        box.hidden = !state.open;
        if (document.activeElement !== from) from.value = range?.from ?? (state.open ? from.value : "");
        if (document.activeElement !== to) to.value = range?.to ?? (state.open ? to.value : "");
      },
    });
  }

  // ── changes ──

  #typed() {
    window.clearTimeout(this.timer);
    this.#apply({ ...this.state, q: this.search.value }, { replace: true });
  }

  /** Take a new state: draw it, write the address (a new entry; typing replaces the entry instead) and say it. */
  #apply(next, { history = true, replace = false, notify = true } = {}) {
    const state = normalize(this.config, next);
    if (sameState(this.config, state, this.state)) {
      this.#show();
      return;
    }
    this.state = state;
    if (this.url && history && this.inAddress()) {
      const address = `${window.location.pathname}${toSearch(this.config, state, window.location.search)}${window.location.hash}`;
      if (replace) window.history.replaceState(window.history.state, "", address);
      else window.history.pushState(window.history.state, "", address);
    }
    this.#show();
    if (notify) this.onChange(this.state, this.query);
  }

  #show() {
    if (document.activeElement !== this.search) this.search.value = this.state.q;
    this.sort.value = this.state.sort;
    for (const section of Object.values(this.sections)) section.draw();
    const count = activeCount(this.config, this.state);
    this.count.textContent = count ? String(count) : "";
    this.count.hidden = !count;
    this.toggle.setAttribute("aria-label", count ? t("components.list_filter.toggle_count", { count }) : t("components.management.filter"));
    this.toggle.classList.toggle("is-on", count > 0);
    this.panelReset.hidden = !count;
    this.barReset.toggleAttribute("data-idle", !isActive(this.config, this.state)); // nothing to reset: it keeps its place, unseen (management.css)
  }
}

/** The labelled orders of the management pages: the six of every page and the page's own after them (`extra`: `[{value, label}]`). */
export function managementSorts(extra = []) {
  return [...STANDARD_SORTS.map((value) => ({ value, label: t(`components.list_filter.sort_${value}`) })), ...extra];
}

/**
 * The bar of a management page (agents, guards, pipelines, actions; ADR-176): the search, the tags of the page's pool (with a search, every
 * one chosen) and the status, the six orders and the page's own, the page's default order (the order its list always had). The tags follow
 * the shared pool of the page (a tag made, renamed or deleted in its management shows at once).
 * @param {HTMLElement} host
 * @param {{page: string, label: string, placeholder?: string, defaultSort?: string, extraSorts?: {value: string, label: string}[],
 *   onChange: (state: object, query: URLSearchParams) => void}} options
 */
export function managementFilterBar(host, { page, label, placeholder, defaultSort = "name", extraSorts = [], onChange }) {
  const [tagFilter, statusFilter] = MANAGEMENT_FILTERS;
  const config = managementConfig({ extraSorts: extraSorts.map((s) => s.value), defaultSort });
  const bar = new ListFilterBar(host, {
    name: page,
    label,
    placeholder,
    filters: [
      { ...tagFilter, label: t("components.list_filter.tags"), search: true, placeholder: t("components.tag_choice.search"), emptyText: t("components.tag_choice.no_match"), noneText: t("components.list_filter.no_tags"), options: [] },
      { ...statusFilter, label: t("components.list_filter.status"), allLabel: t("components.list_filter.all"), options: statusFilter.values.map((value) => ({ value, label: t(`components.list_filter.status_${value}`) })) },
    ],
    sorts: managementSorts(extraSorts),
    defaultSort: config.defaultSort,
    onChange,
  });
  const pool = tagPool(page);
  let last = null;
  const take = (answer) => {
    // a tag of the filter that was renamed or deleted in the management: the filter follows (the address is replaced, not added to)
    const chosen = bar.values("tag");
    const next = last ? followRenames(chosen, last, answer) : chosen;
    last = answer;
    bar.setOptions("tag", answer.tags.map((tag) => ({ value: tag.name, label: tag.name, count: tag.used_by })));
    if (next.length !== chosen.length || next.some((name, i) => name !== chosen[i])) bar.setState({ ...bar.state, values: { ...bar.state.values, tag: next } }, { replace: true });
  };
  pool.subscribe(take);
  if (pool.current) take(pool.current);
  pool.load().catch(() => {}); // without the pool the filter still takes the tags of the address and of a click in a row
  return bar;
}
