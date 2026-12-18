/* The side panel of the flow page: what the shown visit is, the nodes it walked in order (the
 * primary alternative to the canvas: focusable, readable by a screen reader) and the details of the
 * selected one. Everything shown is text (textContent): names, outputs and reasons come from what ran. */
import { fallbackLine } from "../agents/fallback-model.js";
import { icon } from "../components/icons.js";
import { Tabs } from "../components/tabs.js";
import { skipText } from "../components/skip-marker.js";
import { typeOf } from "../editor/node-types.js";
import { contextBlock } from "../tasks/context-block.js";
import { formatDuration, formatTime, secondsBetween, setChip } from "../tasks/history-format.js";
import { fillStep, stepDuration } from "../tasks/history-step.js";
import { STATES } from "./flow-view.js";
import { nameOf } from "./visit-model.js";
import { mergeRounds, pillState, promptsOf, roundsFromDetail, roundsFromLive } from "./trace-model.js";
import { fillPill, traceView } from "./trace-view.js";
import { t } from "../i18n.js";

/** The keys that scroll the panel: pressed in the Trace (or on the panel itself), they pause a live Trace. */
const SCROLL_KEYS = new Set(["ArrowDown", "ArrowUp", "PageDown", "PageUp", "Home", "End", " "]);

/** The controls of the Trace that keep the focus when it is drawn again: the search, the filter, "Show more" and the pill. */
const FOCUS_KEPT = ["data-trace-search", "data-trace-filter", "data-trace-more", "data-trace-live"];

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

/** The time of a visit: up to now while it runs (the server's `finished_at` of a running visit is only the end of its last finished step). */
const visitRunning = (visit) => visit.outcome === "running";
const visitSeconds = (visit) => (visit.started_at ? secondsBetween(visit.started_at, visitRunning(visit) ? null : visit.finished_at) : null);

export class FlowPanel {
  /**
   * @param {object} options
   * @param {HTMLElement} options.root the <aside>
   * @param {HTMLTemplateElement} options.stepTemplate
   * @param {(step: object) => Promise<object>} options.loadStep the step with its whole output (only when it is opened)
   * @param {(nodeId: string, after: number) => Promise<{visit: number, turns: object[]}>} options.loadTurns the rounds an agent node has made, as the server keeps them while it works
   * @param {() => Promise<object>} options.loadContext the run context of the execution (only when its block is opened)
   * @param {(nodeId: string) => void} options.onSelect
   * @param {(visit: object) => void} options.onOpen go down into a visit
   * @param {(visit: object) => void} options.onPass show another pass
   */
  constructor({ root, stepTemplate, loadStep, loadTurns = async () => ({ visit: 0, turns: [] }), loadContext, onSelect, onOpen, onPass }) {
    this.root = root;
    this.stepTemplate = stepTemplate;
    this.loadStep = loadStep;
    this.loadTurns = loadTurns;
    this.turnCache = new Map(); // node id -> {turns: stored rounds of a working agent, key: what the events said when they were read, busy}
    this.orphans = new Map(); // node id -> the rounds of an agent whose step was never written (a stop, a restart), or null when it has none
    this.handlers = { onSelect, onOpen, onPass };
    this.kind = root.querySelector("[data-panel-kind]");
    this.title = root.querySelector("[data-panel-title]");
    this.chips = root.querySelector("[data-panel-chips]");
    this.facts = root.querySelector("[data-panel-facts]");
    this.passes = root.querySelector("[data-panel-passes]");
    this.passText = root.querySelector("[data-pass-text]");
    this.path = root.querySelector("[data-panel-path]");
    this.pathEmpty = root.querySelector("[data-panel-path-empty]");
    this.detail = root.querySelector("[data-panel-detail]");
    this.loadContext = loadContext;
    this.context = contextBlock({ key: "context", onOpen: () => this.refreshContext() });
    root.querySelector("[data-panel-context]").append(this.context);
    this.outputs = new Map(); // step id -> the loaded step
    this.view = null;
    // the registers of the panel (Overview, Trace, Context): the one the user chose is kept while other nodes are selected and is in the address
    this.trace = root.querySelector("[data-panel-trace]");
    this.traceStates = new Map(); // node id -> what the Trace keeps between draws (rows opened, "show more", search, filter)
    this.traceSteps = new Map(); // step id -> its detail (the rounds of a finished agent), read when the Trace is shown
    this.traceDrawn = null; // the Trace drawn now: {source, input, node, state, element}; an interaction with a live one pauses it (card #574)
    this.#listenForReading();
    // the register named in the address, if the panel has it (the built-in ones and those other distributions add, ADR-131 addendum 21)
    const fromAddress = () => ([...root.querySelectorAll("[data-panel-tabs] [role=tab]")].some((tab) => tab.dataset.tab === location.hash.slice(1)) ? location.hash.slice(1) : "overview");
    this.parts = []; // the modules of the registers other distributions add: { render({execution, visit, selected}) }
    this.wanted = fromAddress();
    this.quiet = false; // the panel itself switched a register (a node without rounds was selected): not the user's choice
    this.tabs = new Tabs(root.querySelector("[data-panel-tabs]"), (name) => {
      if (this.quiet) return;
      this.wanted = name;
      history.replaceState(null, "", `#${name}`);
      if (name === "context") this.refreshContext();
    });
    window.addEventListener("hashchange", () => {
      this.wanted = fromAddress();
      if (this.view) this.render(this.view);
    });
    root.querySelector("[data-pass-prev]").addEventListener("click", () => this.#pass(-1));
    root.querySelector("[data-pass-next]").addEventListener("click", () => this.#pass(1));
    this.path.addEventListener("keydown", (event) => this.#onKeydown(event));
  }

  /**
   * @param {object} view
   * @param {import("./visit-model.js").FlowModel} view.model
   * @param {object} view.visit
   * @param {{entries: object[], states: Map}} view.walk
   * @param {string|null} view.selected node id
   */
  render(view) {
    this.view = view;
    const { model, visit, walk } = view;
    const refocus = this.path.contains(document.activeElement) ? document.activeElement.closest("[data-position]")?.dataset.position : null;
    const title = model.titleOf(visit);
    this.kind.textContent = title.graph.kind === "action" ? t("editor.node_types.action_2") : t("common.pipeline");
    this.title.textContent = title.stage ? `${title.stage} › ${title.name}` : title.name;

    const chip = el("span", "history-chip");
    chip.append(el("span"), el("span"));
    chip.firstElementChild.dataset.chipIcon = "";
    chip.lastElementChild.dataset.chipText = "";
    setChip(chip, visit.outcome ?? "stopped");
    if (visit.preview) chip.querySelector("[data-chip-text]").textContent = STATES["not-run"][0]; // a preview: nothing of it ran
    this.chips.replaceChildren(chip);
    this.#facts(visit);
    this.#passes(model, visit);
    this.#path(walk, view.selected);
    this.#details(view);
    this.#trace(view);
    for (const part of this.parts) part.render?.({ execution: model.execution, visit, selected: view.selected });
    if (refocus != null) this.path.querySelector(`[data-position="${refocus}"] .ef-path__main`)?.focus({ preventScroll: true });
  }

  /** The modules of the registers of other distributions (each `{ render }`); they are drawn with the panel. */
  setParts(parts) {
    this.parts = parts;
    if (this.view) this.render(this.view);
  }

  /** Load the run context again, if its block is open (it changes while the execution runs). */
  async refreshContext() {
    if (!this.context.open) return;
    try {
      this.context.show(await this.loadContext());
    } catch {
      this.context.show({ vars: {}, nodes: {} });
      this.context.querySelector("pre").textContent = t("execution.flow_panel.run_context_could_not_be");
    }
  }

  focusTitle() {
    this.title.focus();
  }

  /** Move the focus to the entry of a node (the first time it was reached). */
  focusNode(nodeId) {
    this.path.querySelector(`[data-node-id="${CSS.escape(nodeId)}"] .ef-path__main`)?.focus();
  }

  #facts(visit) {
    const rows = [
      [t("executions.started"), visit.started_at ? formatTime(visit.started_at) : ""],
      [t("executions.duration"), visit.started_at && (visit.finished_at || visitRunning(visit)) ? formatDuration(visitSeconds(visit)) : ""],
      ["Left by", visit.left_port ? (visit.left_port === "error" ? "On Error" : "On Pass") : ""],
    ].filter(([, value]) => value !== "");
    this.facts.replaceChildren(
      ...rows.flatMap(([term, value]) => {
        const dd = el("dd", "", value);
        if (term === t("executions.duration") && visitRunning(visit)) dd.dataset.liveDuration = ""; // counted up by tickDuration()
        return [el("dt", "", term), dd];
      }),
    );
  }

  /** Count the time of the shown visit up while it runs; the page's one clock calls this every second. */
  tickDuration() {
    const cell = this.facts.querySelector("[data-live-duration]");
    if (cell && this.view && visitRunning(this.view.visit)) cell.textContent = formatDuration(visitSeconds(this.view.visit));
  }

  #passes(model, visit) {
    const all = model.passes(visit);
    this.passes.hidden = all.length < 2;
    if (all.length < 2) return;
    const at = all.indexOf(visit);
    this.passText.textContent = t("execution.flow_panel.pass_of", { number: at + 1, total: all.length });
    this.passes.querySelector("[data-pass-prev]").disabled = at === 0;
    this.passes.querySelector("[data-pass-next]").disabled = at === all.length - 1;
  }

  #pass(step) {
    const all = this.view.model.passes(this.view.visit);
    const next = all[all.indexOf(this.view.visit) + step];
    if (next) this.handlers.onPass(next);
  }

  // ── the walked nodes ────────────────────────────────────────────────

  #path(walk, selected) {
    this.pathEmpty.hidden = walk.entries.length > 0;
    const items = walk.entries.map((entry) => this.#pathItem(entry, selected));
    this.path.replaceChildren(...items);
    this.#roving(selected);
  }

  #pathItem(entry, selected) {
    const { node } = entry;
    const li = el("li", "ef-path__item");
    li.dataset.position = String(entry.position);
    li.dataset.nodeId = entry.id;
    li.dataset.state = entry.state;
    li.classList.toggle("is-selected", entry.id === selected);

    const main = el("button", "ef-path__main");
    main.type = "button";
    const kind = typeOf(node);
    const exit = entry.step?.exit_code != null ? t("execution.flow_panel.exit_code_exit_code", { exit_code: entry.step.exit_code }) : null;
    const took = entry.step && kind?.timed ? stepDuration(entry.step) : null;
    main.setAttribute("aria-label", [`${entry.position + 1} ${kind.label}: ${nameOf(node)}`, STATES[entry.state][1], exit, took, entry.children.length ? t("execution.flow_panel.enter_opens") : null].filter(Boolean).join(", "));
    main.setAttribute("aria-current", String(entry.id === selected));
    const seq = el("span", "ef-path__seq", String(entry.position + 1));
    const name = el("span", "ef-path__name");
    name.append(el("span", "ef-path__label", nameOf(node)), el("span", "ef-path__kind", kind.label));
    const facts = [exit && exit.replace("exit code", "exit"), took].filter(Boolean).join(" · ");
    const skipLabel = skipText(entry.step);
    if (skipLabel) main.setAttribute("aria-label", `${main.getAttribute("aria-label")}, ${skipLabel}`);
    const stateLine = el("span", "ef-path__stateline"); // the skip marker (if any) and the state, one cell of the row
    stateLine.append(...(skipLabel ? [this.#skipMark(skipLabel)] : []), this.#stateChip(entry.state));
    main.append(seq, name, stateLine, ...(facts ? [el("span", "ef-path__facts", facts)] : []));
    main.addEventListener("click", () => this.handlers.onSelect(entry.id));
    li.append(main);

    // ONE button however often the step ran: in the opened action the pager ("Pass 1 of 3") leads through the passes
    if (entry.children.length) {
      const open = el("button", "button button--ghost button--sm ef-path__open", t("agents.editor_page.open"));
      open.type = "button";
      open.setAttribute("aria-label", t("execution.flow_panel.open_node", { name: nameOf(node) }));
      open.addEventListener("click", () => this.handlers.onOpen(entry.children[0]));
      li.append(open);
    }
    return li;
  }

  /** The skip marker of a step a dry run skipped, next to its state: the icon, with the tooltip as its title (the row's accessible name says it as well). */
  #skipMark(text) {
    const mark = el("span", "ef-path__skip");
    mark.dataset.skipMarker = "";
    mark.title = text;
    mark.setAttribute("aria-hidden", "true");
    mark.append(icon("fast-forward"));
    return mark;
  }

  #stateChip(state) {
    const [word, , glyph] = STATES[state];
    const chip = el("span", "history-chip ef-path__state");
    chip.dataset.status = state === "pass" || state === "fail" || state === "running" ? state : "stopped";
    const symbol = el("span");
    if (glyph) symbol.append(icon(glyph));
    chip.append(symbol, el("span", "", word));
    return chip;
  }

  /** Only the selected (else the first) entry is in the tab order; the arrow keys move between them. */
  #roving(selected) {
    const mains = [...this.path.querySelectorAll(".ef-path__main")];
    const current = mains.find((m) => m.closest("[data-node-id]").dataset.nodeId === selected) ?? mains[0];
    for (const main of mains) main.tabIndex = main === current ? 0 : -1;
  }

  #onKeydown(event) {
    const main = event.target.closest(".ef-path__main");
    if (!main) return;
    const mains = [...this.path.querySelectorAll(".ef-path__main")];
    const at = mains.indexOf(main);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: mains.length - 1 }[event.key];
    if (to !== undefined) {
      event.preventDefault();
      const next = mains[Math.min(Math.max(to, 0), mains.length - 1)];
      for (const m of mains) m.tabIndex = m === next ? 0 : -1;
      next.focus();
      this.handlers.onSelect(next.closest("[data-node-id]").dataset.nodeId);
    } else if (event.key === "Enter") {
      const entry = this.view.walk.entries[Number(main.closest("[data-position]").dataset.position)];
      if (entry.children.length) {
        event.preventDefault();
        this.handlers.onOpen(entry.children[0]);
      }
    }
  }

  // ── the Execution Trace of the selected agent ───────────────────────

  /** The Trace register: only for a selected agent step (the node that works now, or a finished step), with or without rounds; the register the user chose is kept, else Overview. */
  #trace(view) {
    const { model, visit, walk, selected, agentLive } = view;
    const node = selected ? model.graph(visit).nodes.find((n) => n.id === selected) : null;
    const info = node ? walk.states.get(node.id) : null;
    const step = node ? walk.entries.find((e) => e.id === node.id && e.step)?.step : null;
    // an agent that works has its Trace from the moment the node starts, empty until the first round is heard (the events only tell of it then)
    const liveAgent = node?.kind === "agent" && info?.state === "running" ? (agentLive?.get(node.id) ?? { rounds: [], tokens: null }) : null;
    // a preview has no rounds (the same agent node of the same definition may have run elsewhere: those are not its rounds)
    if (!visit.preview && node?.kind === "agent" && !liveAgent && !step && !this.orphans.has(node.id)) this.#findOrphan(node.id); // the rounds a stopped agent made before its step was written
    const available = Boolean(!visit.preview && node?.kind === "agent" && (liveAgent || step || this.orphans.get(node.id)?.length));
    this.quiet = true;
    this.tabs.setVisible("trace", available);
    this.tabs.select(this.wanted === "trace" && !available ? "overview" : this.wanted, { notify: false });
    this.quiet = false;
    if (!available) {
      this.trace.replaceChildren();
      return;
    }
    this.#drawTrace(node, liveAgent, step);
  }

  /** Ask the server once for the rounds of an agent node that has no step: a run that was stopped keeps them, the Trace then shows them. */
  async #findOrphan(nodeId) {
    this.orphans.set(nodeId, null);
    try {
      const { turns } = await this.loadTurns(nodeId, 0);
      this.orphans.set(nodeId, turns);
    } catch {
      return;
    }
    if (this.orphans.get(nodeId)?.length && this.view?.selected === nodeId) this.render(this.view);
  }

  /** Read the rounds of a working agent again when its events say something changed (a new round, a call finished): one request per change. */
  async #refreshTurns(node, liveAgent) {
    const cache = this.turnCache.get(node.id) ?? { turns: [], key: null, busy: false };
    this.turnCache.set(node.id, cache);
    const key = JSON.stringify([liveAgent.tokens, liveAgent.rounds.map((r) => [r.turn, r.state, r.calls.map((c) => c.state)])]);
    if (cache.busy || cache.key === key) return;
    cache.busy = true;
    try {
      const after = Math.max(0, (cache.turns.at(-1)?.turn ?? 1) - 1); // the last round is written twice: read it again
      const got = await this.loadTurns(node.id, after);
      const byTurn = new Map(cache.turns.map((r) => [r.turn, r]));
      for (const round of got.turns) byTurn.set(round.turn, round);
      cache.turns = [...byTurn.values()].sort((a, b) => a.turn - b.turn);
      cache.key = key;
    } catch {
      cache.key = null;
      return;
    } finally {
      cache.busy = false;
    }
    if (this.view?.selected === node.id) this.render(this.view);
  }

  async #drawTrace(node, liveAgent, step) {
    const state = this.traceStates.get(node.id) ?? { extra: 0, query: "", kind: "all", open: new Map(), paused: false, frozen: null };
    this.traceStates.set(node.id, state);
    const source = `${this.view.visit.index}|${node.id}`; // the Trace of this node in this visit (a pass of a loop is another visit)
    if (state.frozen && state.frozen.source !== source) this.#unfreeze(state); // a pause holds only the Trace it froze, never another pass's
    if (state.frozen) {
      // paused (card #574): the Trace is not drawn again; the rounds that come are counted, the stored ones are still read for the way back to Live
      const now = liveAgent ? mergeRounds(roundsFromLive(liveAgent), roundsFromDetail({ turns: this.turnCache.get(node.id)?.turns ?? [] })) : null;
      if (liveAgent) this.#refreshTurns(node, liveAgent);
      state.frozen.pill = pillState({ paused: true, ended: !liveAgent, frozen: state.frozen.input.rounds, now });
      if (this.trace.firstElementChild !== state.frozen.element) {
        this.#paint(node, state, state.frozen); // another node's Trace was shown meanwhile: the frozen picture again, as the user left it
      } else {
        const button = state.frozen.element.querySelector("[data-trace-live]");
        if (button) fillPill(button, state.frozen.pill);
      }
      return;
    }
    let rounds;
    let totals = {};
    let model = "";
    let fallback = "";
    let prompts = null;
    if (liveAgent) {
      const stored = this.turnCache.get(node.id)?.turns ?? [];
      rounds = mergeRounds(roundsFromLive(liveAgent), roundsFromDetail({ turns: stored }));
      prompts = promptsOf({ turns: stored });
      totals = { totalTokens: liveAgent.tokens ?? null, durationMs: rounds[0]?.startedAt ? Date.now() - rounds[0].startedAt : null };
      this.#refreshTurns(node, liveAgent);
    } else if (!step) {
      const turns = this.orphans.get(node.id) ?? [];
      rounds = roundsFromDetail({ turns });
      prompts = promptsOf({ turns });
    } else {
      if (!this.traceSteps.has(step.id)) {
        this.trace.replaceChildren(el("p", "ef-panel__note", t("execution.trace.loading")));
        try {
          this.traceSteps.set(step.id, (await this.loadStep(step)).detail ?? {});
        } catch {
          this.trace.replaceChildren(el("p", "ef-panel__note", t("execution.trace.unavailable")));
          return;
        }
        if (this.view?.selected !== node.id) return; // another node was selected meanwhile
      }
      const detail = this.traceSteps.get(step.id);
      rounds = roundsFromDetail(detail);
      prompts = promptsOf(detail);
      totals = { totalTokens: detail.usage?.total_tokens ?? step.data?.usage?.total_tokens ?? null, durationMs: detail.duration_ms ?? null };
      model = step.data?.model ?? "";
      fallback = fallbackLine(step.data);
    }
    this.#paint(node, state, { source, input: { rounds, totals, model, fallback, prompts, live: Boolean(liveAgent) } });
  }

  /**
   * Draw a Trace from what it shows (`input`: the rounds, the numbers, the prompts, whether the agent works) and keep it as the one drawn, so
   * that a user's interaction can freeze exactly this picture. A search, the filter and "Show more" draw it again from the same input (a paused
   * Trace: from the frozen input, with the pill as it is now).
   */
  #paint(node, state, { source, input }) {
    const draw = (focus) => {
      const top = this.root.scrollTop;
      // a drawing for an event replaces the controls under the user's hands: the one with the focus keeps it, the search its caret, so the
      // letters typed next reach the search (and pause a live Trace) instead of going nowhere
      const kept = focus ? null : this.#focusInTrace();
      const view = traceView({ ...input, pill: state.frozen?.pill ?? null, state, handlers: { onChange: ({ focus: what } = {}) => draw(what), onToggleLive: () => this.#toggleLive(node, state) } });
      this.trace.replaceChildren(view);
      this.root.scrollTop = top;
      this.traceDrawn = { source, input, node, state, element: view };
      if (state.frozen) state.frozen.element = view;
      const target = focus === "search" ? view.querySelector("[data-trace-search]") : focus === "filter" ? view.querySelector("[data-trace-filter]") : focus === "more" ? view.querySelector("[data-trace-more]") : null;
      if (target) {
        target.focus({ preventScroll: true });
        if (focus === "search") target.setSelectionRange(target.value.length, target.value.length);
      } else if (kept) this.#giveFocusBack(view, kept);
    };
    draw();
  }

  /** The control of the Trace drawn now that has the focus (`FOCUS_KEPT`), with the caret when it is the search; null when the focus is elsewhere. */
  #focusInTrace() {
    const active = document.activeElement;
    if (!active || !this.trace.contains(active)) return null;
    const attribute = FOCUS_KEPT.find((name) => active.hasAttribute(name));
    if (!attribute) return null;
    return { attribute, caret: attribute === "data-trace-search" ? [active.selectionStart, active.selectionEnd, active.selectionDirection] : null };
  }

  /** Give the focus to the same control of a new drawing, and the search its caret. */
  #giveFocusBack(view, { attribute, caret }) {
    const control = view.querySelector(`[${attribute}]`);
    if (!control) return;
    control.focus({ preventScroll: true });
    if (caret) control.setSelectionRange(...caret);
  }

  // ── Live and Paused (card #574) ─────────────────────────────────────
  // A working agent's Trace is Live: every event draws it again. The user's first interaction with it (scrolling the panel, opening a round or the
  // data of a call, the search, the filter, "Show more") pauses it, and so does a click on the pill: from then on it is NOT drawn again (the
  // rounds that come are only counted on the pill) until the pill is clicked, which reads the stored rounds again and draws the newest at the top.

  /** The Trace drawn now is the live Trace of a working agent, shown in the Trace register, and not paused: an interaction with it pauses it. */
  #livePicture() {
    const drawn = this.traceDrawn;
    if (!drawn?.input.live || drawn.state.frozen || this.trace.firstElementChild !== drawn.element) return null;
    if (!this.trace.isConnected || this.trace.closest("[hidden]")) return null; // another register is shown: scrolling there is not reading the Trace
    return drawn;
  }

  /** Freeze the Trace drawn now: keep what it shows; the pill says Paused. */
  #pause() {
    const drawn = this.#livePicture();
    if (!drawn) return;
    const { state } = drawn;
    state.paused = true;
    state.frozen = { source: drawn.source, input: drawn.input, element: drawn.element, pill: pillState({ paused: true }) };
    const button = drawn.element.querySelector("[data-trace-live]");
    if (button) fillPill(button, state.frozen.pill);
  }

  #unfreeze(state) {
    state.paused = false;
    state.frozen = null;
  }

  /** The click on the pill: Live pauses; Paused (or Finished) goes back to Live, reads the stored rounds again and shows the newest at the top. */
  #toggleLive(node, state) {
    if (!state.frozen) {
      this.#pause();
      return;
    }
    this.#unfreeze(state);
    const cache = this.turnCache.get(node.id);
    if (cache) cache.key = null; // read the stored rounds again: what came during the pause, with its texts and results
    this.root.scrollTop = 0;
    if (this.view) this.render(this.view);
    this.root.scrollTop = 0;
    this.trace.querySelector("[data-trace-live]")?.focus({ preventScroll: true }); // the pill was drawn again: the focus stays on it
  }

  /** The interactions that pause a live Trace; registered once, on the panel and on the Trace's container. */
  #listenForReading() {
    const pause = () => this.#pause();
    // scrolling by the user (wheel, touch, the keys, the scrollbar): not the scroll events, which a redraw and a shorter page cause as well
    this.root.addEventListener("wheel", (event) => event.deltaY && pause(), { passive: true });
    this.root.addEventListener("touchmove", pause, { passive: true });
    this.root.addEventListener("pointerdown", (event) => event.target === this.root && pause()); // the scrollbar of the panel
    this.root.addEventListener("keydown", (event) => {
      if (SCROLL_KEYS.has(event.key) && (event.target === this.root || this.trace.contains(event.target)) && !event.target.closest?.("[data-trace-live]")) pause();
    });
    // in the Trace: opening a round, a call's data or the prompts, "Show more", the search, the filter (capture: paused before the view acts)
    this.trace.addEventListener("click", (event) => event.target.closest?.("summary, [data-trace-more]") && pause(), true);
    this.trace.addEventListener("input", pause, true);
    this.trace.addEventListener("change", pause, true);
  }

  // ── the selected node ───────────────────────────────────────────────

  #details(view) {
    const open = new Set([...this.detail.querySelectorAll("details[open]")].map((block) => block.dataset.key));
    const { model, visit, walk, selected } = view;
    const node = selected ? model.graph(visit).nodes.find((n) => n.id === selected) : null;
    if (!node) {
      this.detail.replaceChildren(el("p", "ef-panel__note", t("execution.flow_panel.select_node_path_canvas_see")));
      return;
    }
    const info = walk.states.get(node.id);
    const entries = walk.entries.filter((e) => e.id === node.id);
    const body = [el("h4", "ef-detail__name", nameOf(node)), el("p", "ef-panel__note", `${typeOf(node).label} · ${STATES[info.state][0]}`)];
    if (info.state === "not-run" || info.state === "skipped") {
      body.push(el("p", "ef-panel__note", info.state === "skipped" ? "The execution started after this node, so it was skipped." : "This node did not run in this pass."));
      const preview = info.preview ? model.previewOf(visit, node.id) : null;
      if (preview) {
        // its frozen steps can be read though nothing ran: the same page, every node of it "not run"
        const button = el("button", "button button--ghost button--sm", node.kind === "pipeline" ? t("execution.flow_panel.open_unrun_pipeline") : t("execution.flow_panel.open_unrun_action"));
        button.type = "button";
        button.addEventListener("click", () => this.handlers.onOpen(preview));
        body.push(button);
      }
    }
    for (const entry of entries) {
      if (entry.step) body.push(this.#step(entry.step, open));
      if (entry.children.length) {
        // one button however often it ran: the pager of the opened action leads through the passes
        const button = el("button", "button button--ghost button--sm", t("execution.flow_panel.open_kind", { kind: typeOf(node).label.toLowerCase() }));
        button.type = "button";
        button.addEventListener("click", () => this.handlers.onOpen(entry.children[0]));
        body.push(button);
      }
      if (!entry.step && !entry.children.length && (node.kind === "action" || node.kind === "pipeline")) {
        body.push(el("p", "ef-panel__note", node.definition_id ? t("execution.flow_panel.ran_no_steps") : t("execution.flow_panel.action_has_no_definition_so")));
      }
    }
    this.detail.replaceChildren(...body);
  }

  /** A step as in the History tab; its output is fetched when the block is opened, not before. */
  #step(step, open) {
    const item = fillStep(this.stepTemplate, this.outputs.get(step.id) ?? step, open, { loadDetail: (one) => this.loadStep(one) });
    const block = item.querySelector("[data-step-output]");
    const pre = block.querySelector("pre");
    const truncated = item.querySelector("[data-step-truncated]");
    const load = async () => {
      if (this.outputs.has(step.id) || block.dataset.loading) return;
      block.dataset.loading = "1";
      pre.textContent = t("execution.flow_panel.loading");
      try {
        const full = await this.loadStep(step);
        this.outputs.set(step.id, full);
        pre.textContent = full.output;
        truncated.hidden = !full.output_truncated;
      } catch {
        pre.textContent = t("execution.flow_panel.output_could_not_be_loaded");
      } finally {
        delete block.dataset.loading;
      }
    };
    block.addEventListener("toggle", () => block.open && load());
    if (block.open && !block.hidden) load();
    return item;
  }
}
