/* The flow page of one execution: loads it, keeps it current while it runs and ties the parts
 * together (header, breadcrumb, canvas, panel). The place shown is one visit; it is kept in the URL
 * (?visit=N) so a reload, a shared link and the browser's Back button all restore it. The place of an
 * action or pipeline that did not run (a preview of its frozen steps, see visit-model.js) is
 * ?visit=N&via=<node>[&via=<node>...]: the visit it starts from and the nodes opened from there.
 * Nothing here changes anything on the server. */
import { AlertBar } from "../components/alert-bar.js";
import { icon } from "../components/icons.js";
import { drawRunFlag } from "../components/run-flag.js";
import { sentenceOf } from "../tasks/activity-model.js";
import { loadNodeTypes } from "../editor/node-types.js";
import { request } from "../http.js";
import { runSlot } from "../registry.js";
import { connectEvents } from "../tasks/events.js";
import { executionSeconds, formatDuration, formatTime, originLabel, setChip } from "../tasks/history-format.js";
import { RunningClock } from "../tasks/history-row.js";
import { backTarget } from "./back-link.js";
import { Breadcrumb } from "./breadcrumb.js";
import { shown } from "./failure-model.js";
import { showFailure } from "./failure-view.js";
import { loadContext, loadFlow, loadStep, loadTask, loadTurns } from "./flow-client.js";
import { FlowPanel } from "./flow-panel.js";
import { guardPlaces } from "./flow-guards.js";
import { FlowView } from "./flow-view.js";
import { PANELS_SLOT, panelFactories } from "./flow-slots.js";
import { FlowModel, nameOf, noteAgentCall, noteAgentTurn, noteToolCall } from "./visit-model.js";
import { t } from "../i18n.js";

const REFETCH_MS = 300;

/** A register of another distribution never breaks the page: what its render throws is logged. */
const guarded = (key, render) => (state) => {
  try {
    render(state);
  } catch (problem) {
    console.error(`page-modules: ${PANELS_SLOT}/${key} failed`, problem);
  }
};
const root = document.querySelector("[data-flow]");

class FlowPage {
  constructor() {
    this.ref = root.dataset.taskRef;
    this.executionId = root.dataset.executionId;
    this.model = null;
    this.task = null;
    this.visit = null; // the visit shown
    this.selected = null; // node id
    this.timer = null;
    // the whole run time counts up in the header while the execution runs (from its start time, once a second)
    this.clock = new RunningClock(() => this.#tickDuration());
    this.gone = false;
    this.toolLive = new Map(); // tool node id -> what its calls came to so far, heard while the agent runs (agent.tool_call)
    this.agentLive = new Map(); // agent node id -> the rounds so far, heard while it runs (agent.turn and agent.tool_call)

    this.alert = new AlertBar(root.querySelector("[data-alert]"));
    this.alert.onRetry(() => this.load());
    // the run did not go well: the message at the top (a long text behind the link "Show error", which takes the place of Retry)
    this.failureBar = new AlertBar(root.querySelector("[data-run-failure] [data-alert]"));
    this.failureBar.onRetry(() => this.#showRunError());
    this.live = root.querySelector("[data-live]");
    this.up = root.querySelector("[data-up]");
    this.zoomLabel = root.querySelector("[data-zoom-label]");
    this.crumbs = new Breadcrumb(root.querySelector("[data-crumbs]"), (visit) => this.go(visit));
    this.view = new FlowView({
      viewport: root.querySelector("[data-viewport]"),
      onActivate: (node) => this.activate(node.id),
      onClear: () => this.select(null),
      onZoom: (zoom) => (this.zoomLabel.textContent = `${Math.round(zoom * 100)}%`),
      onShowError: (failure) => this.#showNodeError(failure),
    });
    this.panel = new FlowPanel({
      root: root.querySelector("[data-panel]"),
      stepTemplate: document.getElementById("history-step-template"),
      loadStep: (step) => loadStep(this.ref, this.executionId, step.id),
      loadTurns: (nodeId, after) => loadTurns(this.ref, this.executionId, nodeId, after),
      loadContext: () => loadContext(this.ref, this.executionId),
      onSelect: (nodeId) => this.select(nodeId),
      onOpen: (visit) => this.go(visit),
      onPass: (visit) => this.go(visit, { keepSelection: true }),
    });

    this.up.addEventListener("click", () => this.goUp());
    root.querySelector("[data-zoom-in]").addEventListener("click", () => this.view.zoomBy(1.2));
    root.querySelector("[data-zoom-out]").addEventListener("click", () => this.view.zoomBy(1 / 1.2));
    root.querySelector("[data-zoom-fit]").addEventListener("click", () => this.view.fit());
    window.addEventListener("popstate", () => this.#show(this.#visitFromUrl(), { fit: true }));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !event.defaultPrevented && !event.target.closest?.("input, select, textarea") && this.visit?.parent != null) {
        event.preventDefault();
        this.goUp();
      }
    });
  }

  // ── loading ─────────────────────────────────────────────────────────

  async load() {
    try {
      const [flow, task] = await Promise.all([loadFlow(this.ref, this.executionId), this.task ? this.task : loadTask(this.ref).catch(() => null)]);
      this.task = task;
      this.alert.hide();
      const first = this.model === null;
      this.model = new FlowModel(flow);
      this.guards = flow.guards ?? {};
      this.view.setGuards({ flow, places: guardPlaces(flow) });
      if (flow.execution.status !== "running") {
        this.toolLive.clear(); // the finished steps say it all
        this.agentLive.clear();
      }

      root.querySelector("[data-body]").hidden = false;
      this.#renderHead();
      this.#show(first ? this.#visitFromUrl() : this.visit && this.model.visit(this.visit.index), { fit: first });
      this.panel.refreshContext();
    } catch (error) {
      if (error.status === 404) this.#vanished(this.model ? "This execution was deleted." : "This execution does not exist. It was deleted, or the link is not right.");
      else this.alert.show(error.message || t("execution.flow_page.flow_could_not_be_loaded"), { retry: true });
    }
  }

  /** The whole text of the error of a node in the reader window; the focus goes back to the node when it closes. */
  #showNodeError({ node, text, state }) {
    const name = nameOf(node);
    const title = state === "stopped" ? t("execution.flow_error.title_stopped", { name }) : t("execution.flow_error.title_failed", { name });
    showFailure({ title, text, onClosed: () => this.view.nodeElement(node.id)?.focus() });
  }

  /** The whole text of why the run failed, in the same window. */
  #showRunError() {
    const failure = this.model?.runFailure();
    if (!failure?.text) return;
    const title = failure.state === "stopped" ? t("execution.flow_error.title_run_stopped") : t("execution.flow_error.title_run_failed");
    showFailure({ title, text: failure.text });
  }

  /** At the top: that the run failed or was stopped and why; a text of more than 100 characters is a short line with the link "Show error". */
  #renderFailure() {
    const failure = this.model.runFailure();
    if (!failure) {
      this.failureBar.hide();
      return;
    }
    const { full, long } = shown(failure.text);
    const stopped = failure.state === "stopped";
    const plain = stopped ? t("execution.flow_error.run_stopped") : t("execution.flow_error.run_failed");
    if (!full) this.failureBar.show(plain);
    else if (!long) this.failureBar.show(stopped ? t("execution.flow_error.run_stopped_why", { text: full }) : t("execution.flow_error.run_failed_why", { text: full }));
    else this.failureBar.show(plain, { retry: true, retryLabel: t("execution.flow_error.show_error") });
  }

  /** The execution is gone: say so, with the way back. */
  #vanished(text) {
    this.gone = true;
    window.clearTimeout(this.timer);
    this.clock.dispose();
    root.querySelector("[data-body]").hidden = true;
    root.querySelector("[data-head]").hidden = true;
    this.failureBar.hide();
    root.querySelector("[data-gone]").hidden = false;
    root.querySelector("[data-gone-text]").textContent = text;
    this.alert.hide();
    this.#announce(text);
    root.querySelector("[data-gone-title]").focus();
  }

  /** The live updates of the page's event stream (connectEvents, as the board uses it). */
  handleEvent(type, data) {
    if (!this.model || this.gone) return;
    const taskId = this.model.execution.task_id;
    if (type === "execution.deleted") {
      if (data.task_id === taskId && data.id === this.executionId) this.#vanished(t("execution.flow_page.execution_was_deleted"));
    } else if (type === "execution.updated") {
      if (data.task_id === taskId && data.execution.id === this.model.execution.id) this.#refetch();
    } else if (type === "run.updated") {
      if (data.task_id === taskId && this.model.execution.status === "running") this.#refetch();
    } else if (type === "agent.tool_call") {
      // a tool of an agent of this execution started or ended a call: its node works, then turns green or red
      if (data.task_id === taskId && data.execution_id === this.model.execution.id && this.model.execution.status === "running") {
        noteToolCall(this.toolLive, data);
        noteAgentCall(this.agentLive, data);
        this.#show(this.visit);
      }
    } else if (type === "agent.turn") {
      // an agent of this execution asked its model (a round started or ended): the panel shows the rounds as they come
      if (data.task_id === taskId && data.execution_id === this.model.execution.id && this.model.execution.status === "running") {
        noteAgentTurn(this.agentLive, data);
        this.#show(this.visit);
        this.#catchUp(data.agent_node_id);
      }
    }
  }

  /** An agent of this execution works that the page shows as not started: the steps before it were written after the page read the run (a step
   * without output, like the trigger of an action, is announced with the next save of the run, for an agent only at its end), so the page reads the
   * run again as a run.updated makes it (CI run 47143275823: the Trace register stayed hidden while the agent worked). A read already planned is not
   * put off: the rounds can come faster than the read waits. A preview has no rounds of its own. */
  #catchUp(nodeId) {
    if (this.timer === null && !this.visit?.preview && this.walk?.states.get(nodeId)?.state === "not-run") this.#refetch();
  }

  #refetch() {
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => {
      this.timer = null;
      this.load();
    }, REFETCH_MS);
  }

  // ── where we are ────────────────────────────────────────────────────

  #visitFromUrl() {
    const params = new URLSearchParams(window.location.search);
    const index = Number(params.get("visit"));
    const base = (Number.isInteger(index) && this.model.visit(index)) || this.model.root;
    const via = params.getAll("via");
    // a place that cannot be found (the node is gone, or it is no longer to be previewed) leads to the visit it starts from
    return (base && via.length && this.model.visit([base.index, ...via].join(">"))) || base;
  }

  #url(visit) {
    const query = new URLSearchParams();
    const [real, ...via] = String(visit.index).split(">"); // a preview: the visit it starts from, then the nodes opened from there
    if (visit.parent !== null) query.set("visit", real);
    for (const node of via) query.append("via", node);
    const from = new URLSearchParams(window.location.search).get("from");
    if (from) query.set("from", from); // where the user came from stays with the page (ADR-089)
    const text = query.toString();
    return text ? `${window.location.pathname}?${text}` : window.location.pathname;
  }

  /** The Back buttons lead to where the user came from (`?from=`, a whitelisted word); the name of an action or pipeline is the one that ran. */
  #renderBack() {
    const target = backTarget(new URLSearchParams(window.location.search).get("from"));
    const name = this.model?.execution?.pipeline_name ?? "";
    const texts = {
      board: () => t("execution_flow.back_to_the_board"),
      executions: () => t("execution_flow.back_to_executions"),
      card: () => t("execution_flow.back_to_the_card"),
      action: () => t("execution_flow.back_to_the_action", { name }),
      pipeline: () => t("execution_flow.back_to_the_pipeline", { name }),
    };
    const unnamed = target.named && !name; // an editor whose name is not known: the board
    const href = unnamed ? "/" : target.href;
    const label = unnamed ? texts.board() : texts[target.kind]();
    for (const link of root.querySelectorAll("[data-back]")) {
      link.href = href;
      link.textContent = label;
    }
  }

  /** Go to a visit (a step down, another pass, a breadcrumb item); the browser's Back returns. */
  go(visit, { keepSelection = false, select = null } = {}) {
    if (!visit || visit === this.visit) return;
    window.history.pushState(null, "", this.#url(visit));
    this.selected = keepSelection ? this.selected : select;
    this.#show(visit, { fit: true, announce: true, focus: true });
  }

  goUp() {
    const from = this.visit;
    if (!from || from.parent === null) return;
    this.go(this.model.visit(from.parent), { select: from.entered_via?.node_id ?? null });
    if (this.selected) this.panel.focusNode(this.selected);
  }

  /** A node was clicked (or Enter on it): select it and, if something was entered from it, go there; a node that did not run opens as a preview of its steps. */
  activate(nodeId) {
    this.select(nodeId);
    const child = this.model.childrenVia(this.visit, nodeId)[0] ?? (this.walk?.states.get(nodeId)?.preview ? this.model.previewOf(this.visit, nodeId) : null);
    if (child) this.go(child);
  }

  select(nodeId) {
    this.selected = nodeId;
    this.view.select(nodeId);
    this.#renderPanel();
  }

  #show(visit, { fit = false, announce = false, focus = false } = {}) {
    if (!visit) visit = this.model.root;
    if (!visit) return;
    const changed = visit.index !== this.visit?.index;
    this.visit = visit;
    if (changed && !this.model.graph(visit).nodes.some((n) => n.id === this.selected)) this.selected = null;
    this.walk = this.model.describe(visit, this.toolLive);
    this.view.show(this.model.graph(visit), this.walk, { fit: fit || changed, live: this.model.execution.status === "running" });
    this.view.select(this.selected);
    this.#renderPanel();
    this.#renderBar();
    this.up.hidden = visit.parent === null;
    if (announce) this.#announce(this.#where(visit));
    if (focus) this.panel.focusTitle();
  }

  #renderPanel() {
    this.panel.render({ model: this.model, visit: this.visit, walk: this.walk, selected: this.selected, agentLive: this.agentLive });
  }

  #renderBar() {
    const chain = this.model.chain(this.visit);
    this.crumbs.render(
      chain.map((visit) => {
        const title = this.model.titleOf(visit);
        const all = this.model.passes(visit);
        return { visit, href: this.#url(visit), name: title.name, stage: title.stage, pass: all.length > 1 ? `pass ${all.indexOf(visit) + 1} of ${all.length}` : null };
      }),
    );
  }

  #where(visit) {
    const title = this.model.titleOf(visit);
    const all = this.model.passes(visit);
    const parts = [`${title.graph.kind === "action" ? "Action" : "Pipeline"} ${title.name}`, `level ${visit.level + 1}`, all.length > 1 ? `pass ${all.indexOf(visit) + 1} of ${all.length}` : null];
    return `Showing ${parts.filter(Boolean).join(", ")}`;
  }

  #announce(message) {
    this.live.textContent = "";
    window.requestAnimationFrame(() => (this.live.textContent = message));
  }

  // ── the header ──────────────────────────────────────────────────────

  /** The run time of a running execution, counted from its start time. */
  #tickDuration() {
    const cell = root.querySelector("[data-head-facts] [data-live-duration]");
    const execution = this.model?.execution;
    if (cell && execution?.status === "running") cell.textContent = formatDuration(executionSeconds(execution));
    this.panel.tickDuration(); // the panel's time runs from the same clock
  }

  #renderHead() {
    const { execution } = this.model;
    this.#renderBack();
    this.#renderFailure();
    const artifact = this.task ? `#${this.task.number} ${this.task.title}` : null;
    root.querySelector("[data-head-title]").textContent = `Execution #${execution.number}${artifact ? ` of ${artifact}` : ""}`;
    document.title = `Execution #${execution.number}${artifact ? ` · ${artifact}` : ""} · OpenArtifact`;
    const chip = root.querySelector("[data-head-chip]");
    chip.hidden = false;
    setChip(chip, execution.status);
    drawRunFlag(root.querySelector("[data-head-dry]"), execution); // a dry run or an observed run says so (ADR-086, ADR-088)
    const startedAt = [execution.started_stage_name, execution.started_action_name].filter(Boolean).join(" › ");
    const rows = [
      [t("common.pipeline"), execution.pipeline_name],
      [t("executions.started"), formatTime(execution.started_at)],
      [t("executions.duration"), formatDuration(executionSeconds(execution))],
      [t("executions.started_by"), originLabel(execution.started_by)],
      [t("execution.flow_page.started_at"), startedAt],
    ].filter(([, value]) => value);
    root.querySelector("[data-head-facts]").replaceChildren(
      ...rows.map(([term, value]) => {
        const fact = document.createElement("div");
        fact.className = "ef-fact";
        const dt = document.createElement("dt");
        dt.textContent = term;
        const dd = document.createElement("dd");
        dd.textContent = value;
        if (term === t("executions.duration")) dd.dataset.liveDuration = "";
        fact.append(dt, dd);
        return fact;
      }),
    );
    this.clock.update(execution.status === "running");
    this.#renderGuards();
  }

  /** What the guards did in this execution (ADR-060): one line per firing, with the facts it fired on. */
  #renderGuards() {
    const list = root.querySelector("[data-head-guards]");
    const firings = this.guards?.firings ?? [];
    list.hidden = !firings.length;
    const open = new Set([...list.querySelectorAll("details[open]")].map((block) => block.dataset.key)); // a preview stays open while the run goes on
    list.replaceChildren(
      ...firings.map((firing) => {
        const item = document.createElement("li");
        item.className = "ef-guards__item";
        const name = document.createElement("strong");
        name.textContent = firing.guard_version ? `${firing.guard} v${firing.guard_version}` : firing.guard;
        item.append(icon("shield"), name, document.createTextNode(` ${sentenceOf({ kind: "guard", data: firing })}`));
        const given = guardInputs(firing.inputs);
        if (given) {
          given.dataset.key = `${firing.at}|${firing.guard_id}`;
          given.open = open.has(given.dataset.key);
          item.append(given);
        }
        return item;
      }),
    );
  }
}

/** The values the guard's own action was given (ADR-177), on demand: each input's name and the start of its value as the firing keeps it
 * (300 characters, "…" when it is longer). ``null`` for a firing without inputs. A preview: the action got the value whole. */
function guardInputs(inputs) {
  if (!Array.isArray(inputs) || !inputs.length) return null;
  const block = document.createElement("details");
  block.className = "ef-guards__inputs";
  const summary = document.createElement("summary");
  summary.textContent = t("execution_flow.guard_inputs_show", { count: inputs.length });
  const list = document.createElement("dl");
  for (const input of inputs) {
    const term = document.createElement("dt");
    term.textContent = input.name ?? "?";
    const value = document.createElement("dd");
    value.textContent = `${input.preview ?? ""}${input.cut ? "…" : ""}`;
    list.append(term, value);
  }
  block.append(summary, list);
  return block;
}

const page = new FlowPage();
/** The registers other distributions add to the side panel (ADR-131, addendum 21): their tabs and panels are in the page, their modules fill them. */
const registers = await runSlot(PANELS_SLOT, {
  builtins: panelFactories(),
  ctx: {
    t,
    request,
    panel: (key) => document.getElementById(`ef-tabpanel-${key}`),
    show: (key) => page.panel.tabs.select(key),
  },
});
page.panel.setParts(registers.filter((r) => r.foreign && !r.failed && typeof r.value?.render === "function").map((r) => ({ render: guarded(r.key, r.value.render) })));
loadNodeTypes()
  .then(() => page.load())
  .then(() => {
    let connected = false;
    let stopped = false; // the notice of a stream that is down shows only while it is down
    return connectEvents({
      onEvent: (type, data) => page.handleEvent(type, data),
      onOpen: () => {
        if (stopped) page.alert.hide();
        stopped = false;
        if ((connected || page.model?.execution.status === "running") && page.model) page.load(); // a reconnect (or a run that went on meanwhile): what was missed is not replayed
        connected = true;
      },
      onClosed: () => {
        stopped = true;
        page.alert.show(t("execution.flow_page.live_updates_stopped_reload_page"));
      },
    });
  })
  .catch(() => page.alert.show(t("execution.flow_page.page_could_not_be_loaded"), { retry: true }));
