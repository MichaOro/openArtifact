/* What a flow response says, as questions the viewer asks: which visit is shown, what was walked in
 * it and how, which visits lie below a node, which other passes there are, where it sits in the
 * chain of visits. Pure logic over the plain response (no DOM), so the view and the panel only draw.
 *
 * A "visit" is one pass of the execution through a graph (a pipeline or an action definition); a
 * visit is entered from a node of its parent visit's graph. Node states: pass, fail, running,
 * stopped (the execution was stopped there), skipped (in front of where it started) or not-run.
 *
 * An action or a called pipeline that did not run has no visit, but its frozen definition is in the snapshot: a "preview" is a stand-in visit
 * of that definition (nothing walked, every node not-run) that the page can open. It is made here, never sent by the server, and it is
 * not one of `visits`, so it changes neither the states of its parent nor how the run ended. Its index is text, `<index of a visit>>node>node`:
 * the visit it starts from and the nodes opened one after the other, so a place in the address and a preview of a preview can be found again. */

import { requestFacts } from "./trace-model.js";
import { lastFailure, runFailure, visitFailures } from "./failure-model.js";
import { LOOPS } from "../editor/loop-model.js";
import { kindOfEdge } from "../editor/edge-kinds.js";

/** What a node is called (a linked node carries the name of what it links to, as in the editor). */
export const nameOf = (node) => {
  const name = node.definition_name ?? node.name;
  return node.placement_number ? `${name} #${node.placement_number}` : name; // the same action placed more than once (ADR-082)
};

/**
 * What a tool node did while an agent ran, as a state of the node: `pass` (every call went well), `fail` (at least one call
 * failed), `running` (a call is in progress) or `null` (no call: the node keeps looking unused). `calls` and `errors` count them.
 * @param {{calls?: number, errors?: number, running?: number}|null|undefined} use
 */
export function toolState(use) {
  if (!use) return null;
  const calls = use.calls ?? 0;
  const errors = use.errors ?? 0;
  const running = use.running ?? 0;
  if (!calls && !running) return null;
  return { state: running > 0 ? "running" : errors > 0 ? "fail" : "pass", calls, errors };
}

/** Tell the live tool state of an execution (a map of tool node id to `{running, calls, errors}`) about one `agent.tool_call` event. */
export function noteToolCall(live, event) {
  const use = live.get(event.tool_node_id) ?? { running: 0, calls: 0, errors: 0 };
  if (event.state === "started") use.running += 1;
  else if (event.state === "finished") {
    use.running = Math.max(0, use.running - 1);
    use.calls += 1;
    if (event.ok === false) use.errors += 1;
  }
  live.set(event.tool_node_id, use);
  return live;
}

/**
 * What an agent node does right now, from its events (`agent.turn`, and `agent.tool_call` with the round it belongs to): the rounds so
 * far, each with the start of the answer, the tokens and its calls. `live` is a map of agent node id to `{rounds, tokens}`; the
 * functions keep it up to date and return it. Names, counts and states only (the events carry nothing else).
 * @param {Map<string, {rounds: object[], tokens: number|null}>} live
 */
function roundOf(live, event) {
  const agent = live.get(event.agent_node_id) ?? { rounds: [], tokens: null };
  live.set(event.agent_node_id, agent);
  let round = agent.rounds.find((r) => r.turn === event.turn);
  if (!round) {
    round = { turn: event.turn, state: "running", text: "", tokens: null, error: null, wrapUp: null, startedAt: Date.now(), ms: null, calls: [] };
    agent.rounds.push(round);
    agent.rounds.sort((a, b) => a.turn - b.turn);
  }
  return { agent, round };
}

/** Tell the live rounds about one `agent.turn` event (a request started or ended). */
export function noteAgentTurn(live, event) {
  const { agent, round } = roundOf(live, event);
  if (event.state === "started") {
    round.wrapUp = event.wrap_up ?? null;
  } else {
    round.state = event.error ? "failed" : "done";
    round.ms = Date.now() - (round.startedAt ?? Date.now()); // the time the round took, as this page saw it
    round.error = event.error ?? null;
    round.text = event.text ?? "";
    round.tokens = event.tokens ?? null;
    Object.assign(round, requestFacts(event)); // what the request consisted of, as the loop counted it
    round.finishReason = event.finish_reason ?? null;
    if (event.total_tokens != null) agent.tokens = event.total_tokens;
  }
  return live;
}

/** Tell the live rounds about one `agent.tool_call` event (a call of the round started or ended). */
export function noteAgentCall(live, event) {
  if (event.agent_node_id == null || event.turn == null) return live;
  const { round } = roundOf(live, event);
  if (event.state === "started") {
    round.calls.push({ tool: event.tool, node: event.tool_node_name ?? "", state: "running", ms: null });
  } else {
    const call = round.calls.find((c) => c.tool === event.tool && c.state === "running") ?? round.calls[round.calls.push({ tool: event.tool, node: event.tool_node_name ?? "", state: "running", ms: null }) - 1];
    call.state = event.ok === false ? "failed" : "ok";
    call.ms = event.duration_ms ?? null;
  }
  return live;
}

/** The numbers over the live rounds of one agent: rounds, calls (done, failed) and tokens. `null` when nothing was heard. */
export function liveSummary(agent) {
  if (!agent?.rounds.length) return null;
  const calls = agent.rounds.flatMap((r) => r.calls);
  return { rounds: agent.rounds.length, calls: calls.length, failed: calls.filter((c) => c.state === "failed").length, running: calls.filter((c) => c.state === "running").length, tokens: agent.tokens };
}

/** How far a loop node got, from one of its steps. For Each: `{index, count, done}`, the item it started (`data.index` of `data.count`), or all of them (`done`: the
 * count). Repeat: `{round, maxRounds, done}`, the round it runs (`data.round` of `data.max_rounds`, the limit that counts), `done` when it left by `limit`. `null`
 * for a step that says neither (it failed before the first item or round). */
export function loopProgress(step) {
  const data = step?.data;
  if (Number.isInteger(data?.round) && Number.isInteger(data?.max_rounds)) return { round: data.round, maxRounds: data.max_rounds, done: step.port === "limit" };
  const count = data?.count;
  if (!Number.isInteger(count)) return null;
  if (step.port === "done") return { index: count, count, done: true };
  return Number.isInteger(data.index) ? { index: data.index, count, done: false } : null;
}

const PREVIEW_JOIN = ">";
const FINISHED = { pass: "pass", fail: "fail", running: "running" };
const outcomeState = (outcome) => FINISHED[outcome] ?? "stopped";

export class FlowModel {
  /** @param {object} flow the response of GET .../executions/{id}/flow */
  constructor(flow) {
    this.flow = flow;
    this.visits = flow.visits;
    this.root = flow.visits[0] ?? null;
    this.steps = flow.steps;
    this.previews = new Map(); // index -> the preview, so a place is the same object every time it is asked for
  }

  get execution() {
    return this.flow.execution;
  }

  /** The visit with this index; for the text index of a preview the preview, or the visit entered from that node by now (the node has run since). */
  visit(index) {
    if (typeof index === "string") return this.#place(index);
    return this.visits.find((v) => v.index === index) ?? null;
  }

  /**
   * A stand-in visit of the definition of an action or called pipeline that nothing was entered from: nothing walked, every node not-run.
   * `null` for a node that has no definition in the snapshot, is no action or pipeline, or was entered (that is a visit of the run).
   * @param {object} visit the visit (or preview) holding the node
   * @param {string} nodeId
   */
  previewOf(visit, nodeId) {
    const node = this.graph(visit)?.nodes.find((n) => n.id === nodeId);
    if (!node || (node.kind !== "action" && node.kind !== "pipeline") || !node.definition_id || !this.flow.graphs[node.definition_id]) return null;
    if (String(nodeId).includes(PREVIEW_JOIN) || this.childrenVia(visit, nodeId).length) return null;
    const index = `${visit.index}${PREVIEW_JOIN}${nodeId}`;
    if (!this.previews.has(index)) {
      this.previews.set(index, {
        index,
        preview: true,
        parent: visit.index,
        graph_id: node.definition_id,
        level: (visit.level ?? 0) + 1,
        entered_via: { graph_id: visit.graph_id, node_id: nodeId },
        outcome: null,
        nodes: [],
        edges: [],
        skipped_nodes: [],
        first_seq: null,
        last_seq: null,
        started_at: null,
        finished_at: null,
        left_port: null,
      });
    }
    return this.previews.get(index);
  }

  /** The place a text index names: a visit of the run, then one node after the other (a preview, or the visit entered from the node since). */
  #place(text) {
    const [first, ...path] = text.split(PREVIEW_JOIN);
    let at = /^\d+$/.test(first) ? this.visit(Number(first)) : null;
    for (const id of path) {
      if (!at) return null;
      at = this.childrenVia(at, id)[0] ?? this.previewOf(at, id);
    }
    return at;
  }

  graph(visit) {
    return this.flow.graphs[visit.graph_id];
  }

  /** The visits entered from this visit, in the order they began. */
  children(visit) {
    return this.visits.filter((v) => v.parent === visit.index);
  }

  /** The visits entered from one node of this visit (more than one when the node ran again). */
  childrenVia(visit, nodeId) {
    return this.children(visit).filter((v) => v.entered_via?.node_id === nodeId);
  }

  /** Every pass through the same node of the same parent visit (this one included), the way a
   * loop or a retry runs an action again. One element: it ran once. */
  passes(visit) {
    if (visit.parent === null || visit.preview) return [visit];
    return this.visits.filter((v) => v.parent === visit.parent && v.graph_id === visit.graph_id && v.entered_via?.node_id === visit.entered_via?.node_id);
  }

  /** The visits from the root down to this one. */
  chain(visit) {
    const path = [];
    for (let at = visit; at; at = at.parent === null ? null : this.visit(at.parent)) path.unshift(at);
    return path;
  }

  /** The node of the parent graph this visit was entered from. */
  enteredFrom(visit) {
    if (!visit.entered_via) return null;
    const parent = this.visit(visit.parent);
    return parent ? this.graph(parent).nodes.find((n) => n.id === visit.entered_via.node_id) ?? null : null;
  }

  /** The stage of the entry node, e.g. "Stage 1" for an action of it (null for a called pipeline). */
  stageOf(node, graph) {
    return node?.stage_id ? graph.nodes.find((n) => n.id === node.stage_id) ?? null : null;
  }

  /** The steps recorded inside a visit, in order: of an action visit the steps of its nodes, of a pipeline visit the steps of its own nodes that have one
   * (an If or a Switch between the actions of a stage: it has no action around it; an action's steps belong to the visit of its definition). */
  stepsOf(visit) {
    if (visit.first_seq === null) return [];
    const ids = new Set(this.graph(visit).nodes.map((n) => n.id));
    return this.steps.filter((s) => s.seq >= visit.first_seq && s.seq <= visit.last_seq && ids.has(s.node_id));
  }

  /**
   * What was walked in a visit: `entries` (the nodes in the order reached, each with its step or its
   * child visits), `states` (node id -> state, for every node of the graph) and `edgeOrder`
   * (edge id -> 1, 2, ... in the order gone along), `edgeCount` (edge id -> how often it was gone along, card #238). The tool nodes of an agent that was asked something have their own state
   * (`tool`: its calls and errors): from what the finished steps say (`data.tools`), and while the agent still runs from
   * `live` (see {@link noteToolCall}), a node that never worked stays "not-run".
   */
  describe(visit, live = null) {
    if (visit.preview) live = null; // the same definition may run elsewhere: its tool calls are no news of a preview
    const graph = this.graph(visit);
    const byId = new Map(graph.nodes.map((n) => [n.id, n]));
    const steps = [...this.stepsOf(visit)];
    const last = visit.nodes.length - 1;
    const unfinished = visit.outcome !== "pass" ? outcomeState(visit.outcome) : null;
    const tail = byId.get(visit.nodes[last]);
    const tailStage = tail?.kind === "stage" ? tail.id : tail?.stage_id ?? null;

    const entries = visit.nodes.map((id, position) => {
      const node = byId.get(id);
      const takes = steps.findIndex((s) => s.node_id === id);
      const step = takes >= 0 ? steps.splice(takes, 1)[0] : null;
      const children = this.childrenVia(visit, id);
      let state = "pass";
      if (step) state = step.outcome;
      else if (children.length) state = outcomeState(children[children.length - 1].outcome);
      else if (unfinished && position === last) state = unfinished;
      else if (unfinished && node?.kind === "stage" && id === tailStage) state = unfinished; // the stage holding where it ended
      return { position, id, node, step, children, state };
    });
    const states = new Map();
    const skipped = new Set(visit.skipped_nodes);
    for (const node of graph.nodes) states.set(node.id, { state: skipped.has(node.id) ? "skipped" : "not-run", passes: 0 });
    for (const entry of entries) {
      const known = states.get(entry.id);
      states.set(entry.id, { state: entry.state, passes: Math.max(known?.passes ?? 0, entry.children.length), step: entry.step ?? known?.step ?? null });
    }
    for (const entry of entries) {
      const progress = entry.step && entry.node && entry.node.kind in LOOPS ? loopProgress(entry.step) : null;
      if (progress) states.set(entry.id, { ...states.get(entry.id), loop: progress }); // the last visit of a loop node says how far it got
    }
    for (const entry of entries) {
      for (const used of entry.step?.data?.tools ?? []) {
        const state = states.has(used.node) ? toolState(used) : null;
        if (state) states.set(used.node, { ...state, passes: 0, tool: true });
      }
    }
    const agentsOf = new Map(); // tool node id -> the nodes it hangs below
    for (const edge of graph.edges ?? []) {
      if (kindOfEdge(edge).flowDecoration !== "tool") continue;
      agentsOf.set(edge.source_id, [...(agentsOf.get(edge.source_id) ?? []), edge.target_id]);
    }
    for (const [id, heard] of live ?? []) {
      const known = states.get(id);
      if (!known) continue; // not a node of this graph
      // a tool works only while an agent it hangs below does: a call whose end was never heard is no activity once that agent is over (its counts stay)
      const agents = agentsOf.get(id) ?? [];
      const working = agents.length === 0 || agents.some((agent) => states.get(agent)?.state === "running");
      const use = working ? heard : { ...heard, running: 0 };
      if (!known.tool) {
        const state = toolState(use);
        if (state) states.set(id, { ...state, passes: 0, tool: true });
      } else if (use.running > 0) {
        states.set(id, { ...known, state: "running" }); // the agent asks it again (a loop): it works, its finished calls stay counted
      } // otherwise what a finished step says wins over what was heard live
    }
    for (const [id, info] of states) {
      if ((info.state === "not-run" || info.state === "skipped") && this.previewOf(visit, id)) info.preview = true; // it can be opened as a preview
    }
    const edgeOrder = new Map(visit.edges.map((e, i) => [e.id, i + 1]));
    const edgeCount = new Map(visit.edges.map((e) => [e.id, e.count ?? 1])); // how often an edge was gone along (a flow written before the count has none: once)
    const errors = this.#failures(visit, entries);
    return { entries, states, edgeOrder, edgeCount, errors };
  }

  /** Why the nodes of a visit failed or were stopped, by node id (see failure-model.js): from their own steps, from what failed inside the action or
   * pipeline they run, and, for the node the run ended in, from the note of the execution when no step says it. */
  #failures(visit, entries) {
    const ending = this.visits[this.visits.length - 1];
    const onTheWayOut = Boolean(ending) && this.chain(ending).includes(visit); // only the visits down to where the run ended hold its note
    return visitFailures(entries, {
      inside: (entry) => lastFailure(this.describe(entry.children[entry.children.length - 1]).errors),
      note: onTheWayOut ? this.execution.note : "",
      last: visit.nodes.length - 1,
    });
  }

  /** What the top of the page says when the run failed or was stopped: `{state, text}` or null (see failure-model.js). */
  runFailure() {
    return this.root ? runFailure(this.execution, lastFailure(this.describe(this.root).errors)) : null;
  }

  /** A short description of what the visit is: its graph's name and, for an action, where it sits. */
  titleOf(visit) {
    const graph = this.graph(visit);
    const node = this.enteredFrom(visit);
    const stage = node ? this.stageOf(node, this.graph(this.visit(visit.parent))) : null;
    return { name: node ? nameOf(node) : graph.name, stage: stage ? nameOf(stage) : null, graph };
  }
}
