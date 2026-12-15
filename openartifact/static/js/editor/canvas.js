/* The graph canvas: renders nodes (HTML) and edges (SVG) inside a pannable, zoomable world and
 * turns pointer input into callbacks. It owns no data: nodes/edges are the editor's Maps.
 * With `readOnly` (the flow view of an execution) nodes do not move, ports do not connect, nothing
 * is deleted and edges cannot be picked: only panning, zooming and the notifications remain.
 *
 *  - drag a node to move it (an action stays inside its stage, which grows as needed);
 *  - drag from a port to a port that fits to connect (from an output to an input, or the other way round);
 *  - editor: the right button drags the view; the left button selects (a click, or a frame drawn on the background that
 *    takes every node it touches; Shift adds) and moves the selected nodes together; wheel or the zoom buttons zoom;
 *  - read-only: dragging the background with the left button pans;
 *  - click a node or an edge to select it;
 *  - Mapping view: the connections and ports of the flow take no pointer; a mapping line can be selected (click, tap, Enter), its details read and a reference removed with its Remove button (ADR-159);
 *    a card that is selected (click, tap, Space) keeps its lines full while the others step back, the cards at their other ends are framed, each card carries how many lines come to it and leave it, and its details
 *    are the two lists "gets from" and "gives to" (ADR-181 addendum 1);
 *    a node that leaves a value to map has an anchor of its own (a violet diamond, apart from the ports): dragging from it to another node, or pressing M on a focused node, asks the editor to open the
 *    picker that chooses the value and the place (ADR-160). No connection of the flow is made there and nothing is written by the canvas. */
import { edgeBarTarget } from "./edge-bar-model.js";
import { EDGE_STYLES, actionsOf, clampInStage, boxOf, displayName, nameParts, canConnectFrom, edgePath, fitStage, mappingPath, minStageSize, originOf, portPoint, sizeOf, slotPairs, snapCandidates, snapSpacing, snapToNodes, snapY } from "./geometry.js";
import { icon } from "../components/icons.js";
import { FAILING_PORTS, HEADER, typeOf } from "./node-types.js";
import { EDGE_KINDS, kindOfEdge, kindOfPort } from "./edge-kinds.js";
import { mappingOf } from "./mapping-lines-model.js";
import { validityOf } from "./mapping-validity-model.js";
import { syncBadge } from "./mapping-badge.js";
import { displayText } from "./reference-names.js";
import { GLYPH_WIDTH, edgePill, pillAt, pillWidth } from "./edge-pill.js";
import { MAPPING_LANE, routeMapping } from "./mapping-routes-model.js";
import { barStop, coveredRects, covers, freeAreaPath, nearestLength, overlaps } from "./edge-cover.js";
import { MappingDetails, brokenDetailsOf, detailsOf, guardPlaceLabel, lineLabelWithState, settingLabelOf, verdictWords } from "./mapping-details.js";
import { cardDetailsOf, countsOf, focusOf, stubsOf, stubsWanted, tabOrder } from "./mapping-focus-model.js";
import { syncCounts } from "./mapping-counts.js";
import { t, tn } from "../i18n.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const DRAG_THRESHOLD = 4;
const SNAP_DISTANCE = 8; // screen pixels within which a dragged node settles level with a connected port or on an edge or the centre of another node
const RESIZE_STEP = 10; // a key press on a resize handle changes the stage by this much (Shift: four times)
const MIN_ZOOM = 0.25;
const MAX_ZOOM = 2;
const NUDGE = 8;
const LABEL_HEIGHT = 18; // canvas units: the height of the pill a line carries (edge-pill.js)
const BAR_REACH = 48; // screen pixels the bar of a connection keeps from the cards beside its place on the line
let canvasCount = 0; // the clips of a canvas are named by it: a page may hold more than one
const RELEASE_MIN = 12; // a line must be dragged this far (screen pixels) before releasing it on the canvas opens the menu

const EMPTY_VALIDITY = { broken: [], brokenBy: new Map(), lines: new Map() }; // what the verdicts are while the Mapping view is off
/** The glyph in front of a label on a line that is not fine: a second sign besides the colour and the shape of the line. */
const LINE_GLYPHS = { unfit: "× ", warning: "! " };

const svg = (name, attributes = {}) => {
  const el = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
  return el;
};

export class Canvas {
  /**
   * @param {object} options
   * @param {HTMLElement} options.viewport
   * @param {Map<string, object>} options.nodes
   * @param {Map<string, object>} options.edges
   * @param {object} options.handlers onSelect(selection|null, {focusInspector, keepMulti}), onMoved(node),
   *   onConnect(source, port, target, port, {source_slot, target_slot}), onDelete(selection), onZoom(zoom),
   *   onEdgeDelete(edgeId) and onEdgeStyle(edge, style) for the bar a connection shows on hover (the editor only);
   *   onNodeAction(action, node, button) for the bar under a node ("explore", "delete", "more") and onNodeMenu(node, {x, y})
   *   for a right click on it (the editor only);
   *   read-only: onOpen(node) (Enter on a node), onNodeDrawn(node, el) and onEdgeDrawn(edge, group)
   *   to decorate what was drawn
   * @param {boolean} [options.readOnly]
   * @param {number} [options.minZoom] how far it may zoom out (a wide flow on a phone needs less than the editor)
   */
  constructor({ viewport, nodes, edges, handlers, readOnly = false, minZoom = MIN_ZOOM }) {
    this.viewport = viewport;
    this.nodes = nodes;
    this.edges = edges;
    this.handlers = handlers;
    this.readOnly = readOnly;
    this.minZoom = minZoom;
    this.view = { x: 40, y: 40, zoom: 1 };
    this.selection = null;
    /** @type {Set<string>} the ids of the selected nodes (more than one after a frame was drawn) */
    this.multi = new Set();
    this.elements = new Map();
    this.gesture = null;
    /** The Mapping view (setMapping): the lines the references of the nodes make, read from the nodes once per change of the graph (sync), not per frame. */
    this.mapping = { on: false, model: mappingOf([]), counts: new Map(), stubbed: new Set(), points: new Map(), guards: [], pills: new Map(), sources: new Set(), validity: EMPTY_VALIDITY, brokenOpen: null, listOff: null, problems: null }; // `listOff`: the card whose list is put away (see `dismissCardList`); `guards`: the places of the guards attached to the nodes that map the inputs of their actions (ADR-177 P7); `counts`: card id -> how many lines come to it and leave it (mapping-focus-model.js); `stubbed`: the ids of the lines that have stubs to be reduced to; `points`: line id -> the points of its route (where the details of a card keep clear of); `pills`: line id -> the place of its label in the canvas, where its details are pinned; `sources`: the ids of the nodes that have an anchor; `validity`: what each reference says of itself (mapping-validity-model.js); `brokenOpen`: the node whose broken references are shown; `problems`: how many references need attention

    this.world = viewport.querySelector("[data-world]");
    this.nodeLayer = viewport.querySelector("[data-nodes]");
    this.edgeLayer = viewport.querySelector("[data-edges]");
    this.edgeLayer.append(this.#markers());
    this.cover = this.#createCover(++canvasCount);
    this.covered = [];
    this.hoverAt = null;
    this.hoverEdgeId = null;
    this.barHovered = false;
    this.hideTimer = null;
    this.pointedLine = null; // the id of the mapping line the mouse is over, and the one the keyboard is on: the line they point at is the one the others step back from (`#paintActive`)
    this.focusedLine = null;
    this.pointedRow = false; // the line that is pointed at is the one of a row of a list
    this.unpointTimer = null;
    this.described = null; // the card whose description says how many lines come to it and leave it (the selected one)
    this.edgeBar = this.readOnly ? null : this.#createEdgeBar();
    this.details = this.readOnly ? null : new MappingDetails(viewport, { onClose: () => this.#closeDetails(), onRemove: (index) => this.#removeReference(index), onEdit: (index) => this.#editReference(index), onPick: (id) => this.handlers.onSelect?.({ type: "mapping", id }) }); // the details of the selected mapping line, with a Remove for each reference
    viewport.style.setProperty("--ge-stage-header", `${HEADER}px`); // read by editor.css

    if (!readOnly) {
      viewport.classList.add("is-editor");
      viewport.addEventListener("contextmenu", (event) => event.preventDefault()); // the right button pans
    }
    viewport.addEventListener("click", (event) => {
      const button = event.target.closest("[data-node-action]");
      const el = button?.closest(".ge-node");
      if (button && el && !this.readOnly) this.handlers.onNodeAction?.(button.dataset.nodeAction, this.nodes.get(el.dataset.nodeId), button);
    });
    viewport.addEventListener("dblclick", (event) => {
      // the pointer is captured while a gesture runs, which makes the viewport the target: look under the pointer
      const grip = this.readOnly ? null : document.elementFromPoint(event.clientX, event.clientY)?.closest(".ge-resize");
      if (grip) this.fitToContent(this.nodes.get(grip.closest(".ge-node").dataset.nodeId));
    });
    viewport.addEventListener("pointerdown", (event) => this.#onPointerDown(event));
    viewport.addEventListener("pointermove", (event) => this.#onPointerMove(event));
    viewport.addEventListener("pointerup", (event) => this.#onPointerUp(event));
    viewport.addEventListener("pointercancel", () => this.#cancelGesture());
    viewport.addEventListener("pointerleave", () => {
      this.#leaveEdge();
      this.#pointLine(null);
    });
    viewport.addEventListener("pointerover", (event) => {
      if (event.pointerType === "touch" || this.gesture) return; // a touch has no "over": the tap that selects a line does the same
      const row = event.target.closest?.("[data-point-line]"); // a row of the lists of a selected card points at its line as the line itself does
      this.pointedRow = Boolean(row); // a row that is pressed is gone from the page and its pointer never leaves it: `select` lets go of what a row pointed at
      if (row) this.#pointId(row.dataset.pointLine);
      else this.#pointLine(this.#lineAt(event));
    });
    viewport.addEventListener("focusin", (event) => {
      const line = event.target.closest?.(".ge-mapline, [data-point-line]");
      if (line?.matches(":focus-visible")) this.#focusMapLine(line.dataset.mappingId ?? line.dataset.pointLine); // the keys on a line (or on its row): like the mouse over it
    });
    viewport.addEventListener("focusout", (event) => {
      if (event.target.closest?.(".ge-mapline, [data-point-line]")) this.#focusMapLine(null);
    });
    viewport.addEventListener("wheel", (event) => this.#onWheel(event), { passive: false });
    viewport.addEventListener("keydown", (event) => this.#onKeydown(event));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && ["connect", "map"].includes(this.gesture?.type)) this.#cancelGesture();
    });
    this.#applyView();
  }

  // ── rendering ──────────────────────────────────────────────────────

  /** Reconcile the DOM with the current nodes and edges. */
  sync() {
    if (this.mapping.on) {
      this.mapping.guards = this.handlers.onMapGuards?.() ?? []; // what the guards attached to the nodes give the inputs of their actions: read as texts the watched node holds
      this.mapping.model = mappingOf(this.nodes, this.mapping.guards); // the references of the nodes changed with them: read them again, once
      this.mapping.counts = countsOf(this.mapping.model.lines); // how many lines come to each card and leave it (the counters, the selected card's words)
      this.mapping.sources = this.handlers.onMapSources?.() ?? new Set(); // the nodes that leave a value to map: each has an anchor
      this.#judgeMapping(); // what each reference says of itself, from the same nodes and what the editor knows of the kinds
    }
    for (const [id, el] of this.elements) {
      if (!this.nodes.has(id)) {
        el.remove();
        this.elements.delete(id);
      }
    }
    const ordered = [...this.nodes.values()].sort((a, b) => Boolean(a.stage_id) - Boolean(b.stage_id)); // containers first
    for (const node of ordered) {
      let el = this.elements.get(node.id);
      if (!el) {
        el = this.#createNode(node);
        this.elements.set(node.id, el);
      }
      const host = node.stage_id ? this.elements.get(node.stage_id)?.querySelector(".ge-stage__body") : this.nodeLayer;
      if (host && el.parentElement !== host) host.append(el);
      this.#updateNode(node, el);
    }
    this.drawEdges();
    if (this.selection?.type === "mapping" && !this.mapping.model.lines.some((line) => line.id === this.selection.id)) this.handlers.onSelect?.(null); // the line is gone with its last reference
    this.handlers.onSynced?.();
  }

  /** The small bar under a node: a bin (Delete) and a menu (which has Edit); shown on hover and while it is selected. */
  #nodeBar(type) {
    const bar = document.createElement("div");
    bar.className = "ge-node-bar";
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", t("editor.canvas.node_actions"));
    const inner = document.createElement("div");
    inner.className = "ge-node-bar__inner";
    for (const [action, glyph, label] of [["explore", "tree", t("editor.mapping.open_node")], ["delete", "trash", t("common.delete")], ["more", "more", t("editor.canvas.more_actions")]]) {
      if (action === "delete" && type.fixed) continue; // the trigger, the output and the end are part of the graph
      if (action === "explore" && (type.fixed || type.behaviour === "stage")) continue; // the trigger, the output, the end and a stage leave no values to map
      const button = document.createElement("button");
      button.type = "button";
      button.className = `icon-button icon-button--sm${action === "delete" ? " is-danger" : ""}`;
      button.dataset.nodeAction = action;
      button.title = label;
      button.setAttribute("aria-label", label);
      if (action === "more") button.setAttribute("aria-haspopup", "menu");
      button.append(icon(glyph));
      inner.append(button);
    }
    bar.append(inner);
    return bar;
  }

  #createNode(node) {
    const type = typeOf(node);
    const el = document.createElement(type.constructor.kind === "stage" ? "section" : "div");
    el.className = `ge-node ge-node--${node.kind}`;
    el.dataset.nodeId = node.id;
    el.dataset.behaviour = type.behaviour; // the card's look is keyed by it and by the manifest's colour, not by kind (editor.css)
    if (type.ui?.color) el.style.setProperty("--node-color", `var(--node-${type.ui.color}, var(--node-action))`);
    el.tabIndex = 0;
    const name = document.createElement("strong");
    name.className = "ge-node__name";
    const caption = document.createElement("small");
    caption.className = "ge-node__kind";
    type.render(el, node, { name, caption });
    for (const port of type.ports()) el.append(this.#port(node, type, port));
    if (!this.readOnly) el.append(this.#nodeBar(type));
    if (!this.readOnly && type.behaviour === "stage") for (const side of ["e", "s", "se"]) el.append(this.#resizeHandle(side));
    return el;
  }

  /** A grip on the right edge (e), the bottom edge (s) or the corner (se) of a stage: it makes the stage larger or smaller. */
  #resizeHandle(side) {
    const el = document.createElement("span");
    el.className = `ge-resize ge-resize--${side}`;
    el.dataset.resize = side;
    el.tabIndex = 0;
    el.setAttribute("role", "separator");
    el.setAttribute("aria-orientation", side === "e" ? "vertical" : "horizontal");
    const label = { e: t("editor.canvas.resize_width"), s: t("editor.canvas.resize_height"), se: t("editor.canvas.resize_both") }[side];
    el.setAttribute("aria-label", label);
    el.title = label;
    if (side === "se") el.append(icon("resize-corner")); // the usual grip glyph: diagonal strokes in the lower right half
    return el;
  }

  /** A port dot. A stage's start and end work both ways ("both"): they receive and they feed. */
  #port(node, type, port) {
    const el = document.createElement("span");
    el.className = `ge-port ge-port--${port.name}`;
    el.dataset.port = port.name;
    el.dataset.slot = String(port.slot);
    el.dataset.nodeId = node.id;
    el.dataset.direction = port.direction;
    el.dataset.side = port.side;
    el.setAttribute("aria-hidden", "true");
    this.#name(el, node, type, port);
    return el;
  }

  /** Title and written label of a port (a Switch takes them from the value of its case). */
  #name(el, node, type, port) {
    const label = type.portLabel(port.name, node);
    el.title = label;
    if (type.labelled(port)) el.dataset.label = label;
  }

  /** The name on the card: the system's number first and muted (when the same action is placed more than once), then the name; one line, cut with an
   * ellipsis by the stylesheet, the whole name in the tooltip (ADR-082). A card without a number holds the name as plain text. */
  #drawName(el, node) {
    const { label, number } = nameParts(node);
    el.title = displayName(node);
    if (!number) {
      el.textContent = label;
      return;
    }
    const mark = document.createElement("span");
    mark.className = "ge-node__number";
    mark.textContent = `#${number}`;
    el.replaceChildren(mark, document.createTextNode(` ${label}`));
  }

  #updateNode(node, el) {
    const type = typeOf(node);
    const { width, height } = sizeOf(node);
    el.style.left = `${node.x}px`;
    el.style.top = `${node.y}px`;
    el.style.width = `${width}px`;
    el.style.height = `${height}px`;
    this.#drawName(el.querySelector(".ge-node__name"), node);
    el.setAttribute("aria-label", `${type.label}: ${displayName(node)}`);
    const caption = el.querySelector(".ge-node__kind");
    const text = type.caption(node, this.nodes);
    caption.textContent = text ?? "";
    caption.hidden = text === null;
    el.querySelectorAll(":scope > .ge-port").forEach((port) => {
      const at = type.portLocal(node, port.dataset.port, Number(port.dataset.slot), this.nodes);
      port.style.left = `${at.x}px`;
      port.style.top = `${at.y}px`;
      port.hidden = !type.isVisible(node, port.dataset.port);
      this.#name(port, node, type, { name: port.dataset.port });
    });
    el.classList.toggle("is-selected", this.multi.has(node.id));
    this.#syncAnchor(node, el, type);
    this.#describeMapping(node, el, type);
    this.handlers.onNodeDrawn?.(node, el);
  }

  /** The anchor of a card in the Mapping view: a mark of its own, apart from the ports of the flow, where a drag to another node starts. A node that leaves no value to map has none, and in
   * Definition no card has one. It is a pointer target only (the keyboard and touch have the key M and the entry of the node's menu); a press on it without a drag opens the picker too. */
  #syncAnchor(node, el, type) {
    const wanted = !this.readOnly && this.mapping.on && type.behaviour !== "stage" && this.mapping.sources.has(node.id);
    let anchor = el.querySelector(":scope > .ge-anchor");
    if (!wanted) return anchor?.remove();
    if (!anchor) {
      anchor = document.createElement("span");
      anchor.className = "ge-anchor";
      anchor.dataset.nodeId = node.id;
      anchor.setAttribute("aria-hidden", "true");
      el.append(anchor);
    }
    anchor.title = t("editor.mapping_create.anchor", { node: displayName(node) });
    return undefined;
  }

  /** In the Mapping view a card with no mapping is greyed (`is-unmapped`, a look of its own that every card keeps usable) and every card says in its description what it is mapped with. */
  #describeMapping(node, el, type) {
    const { on, model } = this.mapping;
    const broken = on ? (this.mapping.validity.brokenBy.get(node.id) ?? []) : []; // a stage holds no reference of its own: only the place of a guard attached to it can
    const idle = on && type.behaviour !== "stage" && !model.connected.has(node.id) && !broken.length; // a node with a broken reference is not "not mapped": it has one that needs mending
    el.classList.toggle("is-unmapped", idle);
    this.#syncBadge(node, el, type, broken);
    syncCounts(el, on && !this.readOnly ? (this.mapping.counts.get(node.id) ?? null) : null); // how many lines come to the card and leave it, in the corner (a card with none has no counter)
    if (!on || type.behaviour === "stage") return el.removeAttribute("aria-description");
    const names = (model.partners.get(node.id) ?? []).map((id) => this.nodes.get(id)).filter(Boolean).map((other) => displayName(other));
    const mapped = names.length ? t("editor.view_tabs.mapped_with", { names: names.join(", ") }) : broken.length ? "" : t("editor.view_tabs.not_mapped");
    const counted = this.described === node.id ? this.#countWords(node.id) : []; // the card that is selected says how many lines come to it and leave it; the others keep their description as it was
    el.setAttribute("aria-description", [mapped, broken.length ? tn("editor.mapping_validity.card_broken", broken.length) : "", ...counted].filter(Boolean).join(". "));
  }

  /** What a card says of its lines in words: "Gets values from 2 nodes" and "Gives values to 3 nodes" (the one that is nought is left out). */
  #countWords(id) {
    const counts = this.mapping.counts.get(id);
    return counts ? [counts.gets ? tn("editor.mapping_focus.gets", counts.gets) : "", counts.gives ? tn("editor.mapping_focus.gives", counts.gives) : ""].filter(Boolean) : [];
  }

  /** What each reference of the graph says of itself (mapping-validity-model.js), from the nodes and what the editor knows of the kinds, the answer formats and the values it offers. */
  #judgeMapping() {
    const facts = { kinds: (kind) => typeOf(kind), ...(this.handlers.onMapFacts?.() ?? {}), guards: this.mapping.guards };
    this.mapping.validity = validityOf(this.nodes, this.mapping.model, facts);
    const { validity } = this.mapping;
    if (this.mapping.brokenOpen && !validity.brokenBy.has(this.mapping.brokenOpen)) this.mapping.brokenOpen = null; // the last of them was mended: nothing left to show
    const unfit = [...validity.lines.values()].reduce((sum, line) => sum + line.verdicts.filter((v) => v.state === "unfit" || v.state === "warning").length, 0);
    const problems = unfit + validity.broken.length;
    if (problems !== this.mapping.problems) {
      const first = this.mapping.problems === null;
      this.mapping.problems = problems;
      if (!first) this.handlers.onMapProblems?.(problems); // said politely when it changes while the view is shown; the tab's own announcement has it when the view opens
    }
  }

  /** How many references need attention now: those that do not fit, those that warn and those that are broken. */
  get mappingProblems() {
    return this.mapping.problems ?? 0;
  }

  /** The badge of the broken references on the card of the node that holds them. */
  #syncBadge(node, el, type, broken) {
    const open = this.mapping.brokenOpen === node.id;
    syncBadge(el, { count: this.readOnly ? 0 : broken.length, name: displayName(node), open, controls: this.details?.id, onToggle: () => this.#toggleBroken(node.id) });
  }

  /** The badge was pressed: the broken references of that node are shown next to it, or hidden when they were. */
  #toggleBroken(id) {
    const open = this.mapping.brokenOpen === id;
    if (this.selection?.type === "mapping") this.handlers.onSelect?.(null); // one thing is shown in the details at a time
    this.mapping.brokenOpen = open ? null : id;
    this.sync();
    if (open) this.elements.get(id)?.querySelector(".ge-broken")?.focus({ preventScroll: true });
    else this.details?.focusRemove(0);
  }

  /** Close the details: the broken references of a node, or the selected line. */
  #closeDetails() {
    if (!this.mapping.brokenOpen && this.selection?.type === "node") {
      const id = this.selection.id; // the details of a card are closed by letting go of the card; the keys stay on it
      this.handlers.onSelect?.(null);
      this.elements.get(id)?.focus({ preventScroll: true });
      return;
    }
    if (this.mapping.brokenOpen) {
      const id = this.mapping.brokenOpen;
      this.mapping.brokenOpen = null;
      this.sync();
      this.elements.get(id)?.querySelector(".ge-broken")?.focus({ preventScroll: true });
      return;
    }
    this.handlers.onSelect?.(null);
  }

  /** Show or hide the Mapping view: the lines of the references, the cards with no mapping greyed, the connections of the flow muted and inert. The cards stay where they are.
   * What belongs to the other view is let go of: a connection that was selected in Definition is not selected in Mapping (nothing there may delete it), a line that was selected
   * in Mapping is not selected in Definition. */
  setMapping(on) {
    if (this.mapping.on === on) return;
    this.mapping.on = on;
    if (!on && this.gesture?.type === "map") this.#cancelGesture(); // a drag from an anchor does not outlive the view
    this.viewport.classList.toggle("is-mapping", on);
    if (on) this.edgeLayer.removeAttribute("aria-hidden"); // the lines are buttons: what a screen reader can reach may not sit in a hidden layer
    else this.edgeLayer.setAttribute("aria-hidden", "true");
    this.hoverEdgeId = null;
    if (!on) Object.assign(this.mapping, { model: mappingOf([]), counts: new Map(), stubbed: new Set(), points: new Map(), guards: [], sources: new Set(), validity: EMPTY_VALIDITY, brokenOpen: null, listOff: null, problems: null });
    this.sync();
    if (this.selection?.type === (on ? "edge" : "mapping")) this.handlers.onSelect?.(null);
  }

  /** How many lines the Mapping view draws now. */
  get mappingLines() {
    return this.mapping.model.lines.length;
  }

  /** Redraw every edge (cheap: a handful of paths). */
  drawEdges() {
    const active = document.activeElement;
    const focused = active && this.edgeLayer.contains(active) ? active.closest(".ge-mapline")?.dataset.mappingId : null; // a redraw makes new groups: the focus goes to the one that had it
    this.edgeLayer.querySelectorAll(".ge-edge, .ge-mapline, .ge-mapline-labels").forEach((el) => el.remove());
    this.#drawCover();
    if (this.mapping.on) this.#drawMapping(); // first, so that the connections of the flow lie above them and keep the pointer
    const used = new Set();
    for (const edge of this.edges.values()) {
      const source = this.nodes.get(edge.source_id);
      const target = this.nodes.get(edge.target_id);
      if (!source || !target) continue;
      const kind = kindOfEdge(edge); // what differs between kinds of connection is data (edge-kinds.js)
      const d = edgePath(portPoint(source, edge.source_port, this.nodes, edge.source_slot), portPoint(target, edge.target_port, this.nodes, edge.target_slot), boxOf(source, this.nodes), boxOf(target, this.nodes), { style: edge.style, kind });
      const group = svg("g", { class: `ge-edge ge-edge--${kind.cssName(edge)}`, "data-edge-id": edge.id });
      if (this.mapping.on) group.setAttribute("aria-hidden", "true"); // in Mapping the connections of the flow are a muted picture and nothing to reach
      if (this.selection?.type === "edge" && this.selection.id === edge.id) group.classList.add("is-selected");
      const free = `url(#${this.cover.free.id})`; // a line is drawn in full only where no card is, and only there it can be reached
      const line = svg("path", kind.arrow ? { class: "ge-edge__line", d, "clip-path": free, "marker-end": `url(#ge-arrow-${FAILING_PORTS.includes(edge.source_port) ? "error" : "pass"})` } : { class: "ge-edge__line", d, "clip-path": free });
      const through = svg("path", { class: "ge-edge__through", d, "clip-path": `url(#${this.cover.covered.id})` }); // over the cards a pale copy of it shows where it runs
      group.append(...(this.readOnly ? [line] : [svg("path", { class: "ge-edge__hit", d, "clip-path": free }), line]), through);
      this.edgeLayer.append(group);
      if (kind.label) group.append(edgePill(line, kind.label, "ge-edge__label")); // what this kind of connection is called on the line (the way back of a loop)
      this.handlers.onEdgeDrawn?.(edge, group);
      used.add(`${edge.source_id}|${edge.source_port}|${edge.source_slot}`).add(`${edge.target_id}|${edge.target_port}|${edge.target_slot}`);
    }
    for (const el of this.nodeLayer.querySelectorAll(".ge-node--stage > .ge-port")) {
      el.classList.toggle("is-used", used.has(`${el.dataset.nodeId}|${el.dataset.port}|${el.dataset.slot}`));
    }
    this.#placeBar();
    if (focused) this.#focusLine(focused);
    this.#placeDetails();
    this.#paintActive();
  }

  /** The line a pointer belongs to: the line it is on, except where it is on the label of another: the hit area of a line (24 units wide) lies over the label of a neighbour that runs a lane (12 units) beside
   * it, and a label is its line's, whatever is drawn over it. (A label that overhangs a card is the card's: it takes no pointer.) */
  #lineAt(event) {
    const line = event.target.closest?.(".ge-mapline") ?? null;
    if (!line) return null;
    for (const label of this.edgeLayer.querySelectorAll(".ge-mapline__label:not(.is-over-card)")) {
      if (label.closest(".ge-mapline.is-stub:not(.is-active)")) continue; // the label of a line that is reduced to its stubs is not there (editor.css)
      const box = label.getBoundingClientRect();
      if (event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom) return label.closest(".ge-mapline") ?? line;
    }
    return line;
  }

  /** The mouse is over a line (its group), or over nothing of the lines (`null`): a moment later, so that crossing the gap between a line and its label does not flicker. */
  #pointLine(group) {
    this.#pointId(group?.dataset.mappingId ?? null);
  }

  /** The same for a line told by its id: the row of a selected card's list is not a group of the lines but points at one. */
  #pointId(id) {
    clearTimeout(this.unpointTimer);
    if (id) {
      if (this.pointedLine !== id) {
        this.pointedLine = id;
        this.#paintActive();
      }
    } else if (this.pointedLine) {
      this.unpointTimer = setTimeout(() => {
        this.pointedLine = null;
        this.#paintActive();
      }, 80);
    }
  }

  #focusMapLine(id) {
    if (this.focusedLine === id) return;
    this.focusedLine = id;
    this.#paintActive();
  }

  /** The card that is selected, when the Mapping view has something to say of it: one card (not a frame of several) that is on a line. Its lines are the ones that stay full. */
  #focusedCard() {
    const picked = this.selection;
    if (!this.mapping.on || this.readOnly || picked?.type !== "node" || this.multi.size > 1) return null;
    return this.mapping.counts.has(picked.id) ? picked.id : null;
  }

  /** What stays full while the others step back: the line that is pointed at (the mouse over it or its row, else the keyboard on it, else the one that is selected) and, when there is none, the lines of the
   * card that is selected. Those lines are `is-active`; the layer says so (`has-active-line`) and the others step back (editor.css); the cards at the other ends of them (of the one line: both) have
   * `is-line-end`. In a crowded graph (more than `STUB_THRESHOLD` lines) the lines of no concern are reduced to stubs (`is-stub`, `has-stubs`) while a card is selected, also while one line is pointed at, so
   * the picture keeps its shape; a line that is broken or does not fit is never reduced. A line that is not there (a redraw took it away, the view was left) points at nothing. Only classes change: no line is drawn again for it. */
  #paintActive() {
    const on = this.mapping.on && !this.readOnly;
    const wanted = on ? (this.pointedLine ?? this.focusedLine ?? (this.selection?.type === "mapping" ? this.selection.id : null)) : null;
    const groups = on ? [...this.edgeLayer.querySelectorAll(".ge-mapline")] : [];
    const group = wanted ? groups.find((el) => el.dataset.mappingId === wanted) : null;
    const card = on ? this.#focusedCard() : null;
    const focus = card ? focusOf(this.mapping.model.lines, card) : null;
    const own = group ? new Set([group.dataset.mappingId]) : (focus?.lineIds ?? new Set()); // the line pointed at wins over the card, for as long as it is pointed at
    const stubs = Boolean(focus) && stubsWanted(this.mapping.model.lines.length);
    this.edgeLayer.classList.toggle("has-active-line", own.size > 0 && groups.some((el) => own.has(el.dataset.mappingId)));
    this.edgeLayer.classList.toggle("has-card-focus", Boolean(focus) && !group);
    this.edgeLayer.classList.toggle("has-stubs", stubs);
    for (const el of groups) {
      const id = el.dataset.mappingId;
      el.classList.toggle("is-active", own.has(id));
      el.classList.toggle("is-stub", stubs && !focus.lineIds.has(id) && !own.has(id) && this.mapping.stubbed.has(id) && !this.#stateOf({ id }));
    }
    for (const el of this.edgeLayer.querySelectorAll(".ge-mapline-labels__item")) {
      const mine = groups.find((g) => g.dataset.mappingId === el.dataset.mappingId); // the seen label has the state of its line's group
      el.classList.toggle("is-active", Boolean(mine?.classList.contains("is-active")));
      el.classList.toggle("is-stub", Boolean(mine?.classList.contains("is-stub")));
      el.classList.toggle("is-focus", this.focusedLine === el.dataset.mappingId);
    }
    const ends = group ? new Set([group.dataset.mappingFrom, group.dataset.mappingTo]) : (focus?.ends ?? new Set());
    for (const [id, el] of this.elements) el.classList.toggle("is-line-end", ends.has(id));
    if (card !== this.described) {
      const before = this.described;
      this.described = card; // the selected card says in its description how many lines come to it and leave it, and it is said once when it is picked
      for (const id of [before, card]) {
        const node = id ? this.nodes.get(id) : null;
        if (node && this.elements.has(id)) this.#describeMapping(node, this.elements.get(id), typeOf(node));
      }
      if (card) this.handlers.onMapFocus?.(t("editor.mapping_focus.selected", { node: displayName(this.nodes.get(card)), counts: this.#countWords(card).join(". ") }));
    }
  }

  /** The lines of the mapping: a dotted line from the card whose data is addressed to the card that uses it, ending in an arrow, the last segment of the reference (or the segments, listed)
   * on it and the complete references as its tooltip. The geometry is worked out here for every frame (it follows a card that is dragged, as the connections do); what is drawn is
   * read once per change of the graph (`sync`). A line is no connection: it is no `.ge-edge`, so nothing restyles it or deletes it. It runs behind the cards (it is drawn only where no card
   * is, and only there it takes the pointer, so a click meant for a card reaches the card); it can be selected (a press, a tap or Enter), and then its details are pinned next to its label,
   * which sits on a free stretch of the line and takes the pointer too. */
  #drawMapping() {
    const kind = EDGE_KINDS.mapping;
    const free = `url(#${this.cover.free.id})`;
    this.mapping.pills = new Map();
    this.mapping.stubbed = new Set();
    this.mapping.points = new Map();
    const routes = this.#routeMapping();
    const crowded = stubsWanted(this.mapping.model.lines.length); // in a crowded graph every line has its two stubs ready, for the time a card is selected (editor.css)
    // the lines are made in the order of the settings; they are reached with the keyboard in the order of the page, so they are put in the order of where they are (top-left to bottom-right)
    const cardBox = (id) => (this.nodes.has(id) ? boxOf(this.nodes.get(id), this.nodes) : null);
    const shown = []; // the labels as they are SEEN: copies in a layer above all the lines (see below)
    const ordered = tabOrder(this.mapping.model.lines, { boxOf: cardBox, startOf: (line) => routes.get(line.id)?.start });
    for (const mapped of ordered) {
      const from = this.nodes.get(mapped.from);
      const to = this.nodes.get(mapped.to);
      if (!from || !to) continue;
      const route = routes.get(mapped.id);
      if (route?.points) this.mapping.points.set(mapped.id, route.points);
      const d = route?.d ?? mappingPath(boxOf(from, this.nodes), boxOf(to, this.nodes), { offset: MAPPING_LANE }).d; // the safety net: a line the router left out is drawn as it always was
      const selected = this.selection?.type === "mapping" && this.selection.id === mapped.id;
      const judged = this.mapping.validity.lines.get(mapped.id);
      const state = this.#stateOf(mapped);
      const group = svg("g", {
        class: `ge-mapline ge-mapline--${kind.cssName(mapped)}${state ? ` is-${state}` : ""}${selected ? " is-selected" : ""}${route?.mode === "fallback" ? " is-fallback" : ""}`,
        "data-mapping-id": mapped.id,
        "data-mapping-from": mapped.from,
        "data-mapping-to": mapped.to,
        "data-mapping-label": mapped.label,
        "data-mapping-route": route?.mode ?? "fallback",
        role: "button",
        tabindex: "0",
        "aria-label": lineLabelWithState(mapped, this.nodes, displayName, judged),
        "aria-expanded": String(selected),
      });
      if (selected && this.details) group.setAttribute("aria-controls", this.details.id);
      const marker = `url(#ge-arrow-${kind.cssName(mapped)}${state === "unfit" ? "-unfit" : ""})`;
      const line = svg("path", { class: "ge-mapline__line", d, "clip-path": free, "marker-end": marker });
      const hit = svg("path", { class: "ge-mapline__hit", d, "clip-path": free });
      const stubs = crowded && route ? stubsOf(route.points) : null; // the two ends of the line, nothing between them
      if (stubs) this.mapping.stubbed.add(mapped.id);
      const title = svg("title");
      const trouble = (judged?.verdicts ?? []).flatMap((verdict, at) => {
        const said = verdict.state === "unfit" || verdict.state === "warning" ? verdictWords(verdict, { node: displayName(from) }) : null;
        return said ? [`${LINE_GLYPHS[verdict.state]}${displayText(mapped.occurrences[at].shown, this.nodes)}: ${said.label}. ${said.text}`] : [];
      });
      const guarded = [...new Set(mapped.occurrences.filter((each) => each.guard).map((each) => `→ ${guardPlaceLabel(each.guard)}`))]; // the places of guards the line leads into (ADR-177 P7)
      title.textContent = [t("editor.view_tabs.line_title", { from: displayName(from), to: displayName(to) }), ...mapped.references.map((text) => displayText(text, this.nodes)), ...guarded, ...trouble].join("\n");
      group.append(title, hit, line);
      if (stubs) group.append(svg("path", { class: "ge-mapline__stub-hit", d: stubs, "clip-path": free }), svg("path", { class: "ge-mapline__stub", d: stubs, "clip-path": free, "marker-end": marker }));
      this.edgeLayer.append(group);
      const text = `${state ? LINE_GLYPHS[state] : ""}${mapped.label}`;
      const glyph = guarded.length ? icon("shield", "ge-mapline__glyph") : null; // a line that leads into the place of a guard carries the shield of the cards in its label
      let pill;
      let place;
      if (route) {
        // the router has put the label where it is clear of the cards, of the other labels and of the other lines; where the gap between the cards is narrower than the label it reaches over the edge of a card
        place = { x: route.label.x, y: route.label.y };
        pill = pillAt(place, text, "ge-mapline__label", { glyph });
        if (route.label.overCard) pill.classList.add("is-over-card"); // a label that reaches over a card takes no pointer: what is meant for the card reaches the card
        if (route.label.beside) pill.classList.add("is-beside");
        group.append(svg("circle", { class: "ge-mapline__start", cx: route.start.x, cy: route.start.y, r: 3.6 })); // the dot where the data comes from, after the line (the arrow shows where it goes)
      } else {
        // the safety net: the label sits on the free stretch of the line, clear of the cards on both sides; where no stretch is long enough it sits in the middle of the longest one
        const total = line.getTotalLength();
        const half = (pillWidth(text) + (glyph ? GLYPH_WIDTH : 0)) / 2;
        const at = barStop(total, (length) => covers(this.covered, line.getPointAtLength(length)), null, half);
        pill = edgePill(line, text, "ge-mapline__label", at);
        place = line.getPointAtLength(at);
        if (overlaps(this.covered, { x: place.x - half, y: place.y - LABEL_HEIGHT / 2, width: 2 * half, height: LABEL_HEIGHT })) pill.classList.add("is-over-card");
      }
      group.append(pill);
      // The pill in the group is the label as it always was (the name of the line's parts, what the pointer and the tests reach), and is not seen: a line is drawn over what lies before it, so a line that is
      // highlighted, or only later in the order, would lie over it. What is seen is a copy in a layer of its own after every group of a line, so every label is above every line. The copy takes no pointer and
      // is no `.ge-mapline` (it has no role, no focus, no data of the line but its id): a press, a hover and the focus go the way they always went, through the line's group and its pill.
      const copy = svg("g", { class: `ge-mapline-labels__item${selected ? " is-selected" : ""}${state ? ` is-${state}` : ""}${route?.mode === "fallback" ? " is-fallback" : ""}`, "data-mapping-id": mapped.id });
      copy.append(pillAt(place, text, "ge-mapline__shown", { glyph: guarded.length ? icon("shield", "ge-mapline__glyph") : null }));
      if (pill.classList.contains("is-over-card")) copy.classList.add("is-over-card");
      shown.push(copy);
      this.mapping.pills.set(mapped.id, place);
    }
    const layer = svg("g", { class: "ge-mapline-labels", "aria-hidden": "true" });
    layer.append(...shown);
    this.edgeLayer.append(layer);
  }

  /** What is told of a line by more than its colour: `unfit` or `warning` (the shape of the line, a sign in its label and words), else null. */
  #stateOf(mapped) {
    const state = this.mapping.validity.lines.get(mapped.id)?.state;
    return state === "unfit" || state === "warning" ? state : null;
  }

  /** Is a card or a stage being moved or resized right now (the gesture has begun to move, it is not let go)? Every move of the pointer redraws the lines then, and the router leaves the grid out of
   * those drawings (`interactive`); the drawing at the drop has it. Panning and zooming move the view, not the cards, and do not redraw the lines. */
  #dragging() {
    const g = this.gesture;
    return Boolean(g?.moved && (g.type === "move" || g.type === "resize"));
  }

  /** The routes of the lines (mapping-routes-model.js): the cards are what a line runs round, a stage is the frame a line may end at and keeps out of the name of. A failure of the router leaves every line to the
   * safety net, which draws what was drawn before the router: a bad picture is better than none. */
  #routeMapping() {
    const cards = new Map();
    const frames = new Map();
    for (const node of this.nodes.values()) (typeOf(node).behaviour === "stage" ? frames : cards).set(node.id, boxOf(node, this.nodes));
    const nameOf = (id) => (this.nodes.has(id) ? displayName(this.nodes.get(id)) : "");
    const lines = this.mapping.model.lines.map((mapped) => {
      const state = this.#stateOf(mapped);
      const guarded = mapped.occurrences.some((each) => each.guard);
      // `key`: what stays the same about the line when the graph is loaded again, copied or imported (ids do not): the names of its two cards and the segments of its references. It breaks the ties the places of the cards leave.
      const key = [nameOf(mapped.from), nameOf(mapped.to), ...mapped.segments].join("\u0001");
      return { id: mapped.id, key, from: mapped.from, to: mapped.to, width: pillWidth(`${state ? LINE_GLYPHS[state] : ""}${mapped.label}`) + (guarded ? GLYPH_WIDTH : 0) };
    });
    try {
      return routeMapping(lines, cards, { frames, interactive: this.#dragging() });
    } catch (error) {
      console.error("The lines of the Mapping tab could not be routed", error);
      return new Map();
    }
  }

  /** The details of the selected line pinned next to its label, or hidden when no line is selected (or the line is gone). Placed again after every redraw and every move of the view. */
  #placeDetails() {
    if (!this.details) return;
    const open = this.mapping.on ? this.mapping.brokenOpen : null;
    const broken = open ? this.mapping.validity.brokenBy.get(open) : null;
    const holder = open ? this.nodes.get(open) : null;
    if (open && holder && broken?.length) {
      const box = boxOf(holder, this.nodes); // next to the card that holds them, on its right
      this.details.show(brokenDetailsOf(open, broken, this.nodes, { nameOf: displayName, settingOf: settingLabelOf }), { x: this.view.x + (box.x + box.width) * this.view.zoom + 12, y: this.view.y + box.y * this.view.zoom });
      return;
    }
    const line = this.mapping.on && this.selection?.type === "mapping" ? this.mapping.model.lines.find((l) => l.id === this.selection.id) : null;
    const at = line ? this.mapping.pills.get(line.id) : null;
    const card = line ? null : this.#focusedCard(); // a selected card shows its two lists, beside it
    if (card && this.mapping.listOff === card) return this.details.hide(); // unless they were put away
    if (card) {
      const { x, y, width, height } = boxOf(this.nodes.get(card), this.nodes);
      const { zoom } = this.view;
      const words = { nameOf: displayName, settingOf: settingLabelOf };
      const screen = (b) => ({ left: this.view.x + b.x * zoom, top: this.view.y + b.y * zoom, right: this.view.x + (b.x + b.width) * zoom, bottom: this.view.y + (b.y + b.height) * zoom });
      const focus = focusOf(this.mapping.model.lines, card);
      const { ends } = focus;
      const avoid = []; // the other cards, those at the other ends of its lines counting more: the lists stand where they cover the least of them (`detailsSpotOf`); a stage is a frame round cards, not one of them
      for (const [id, other] of this.nodes) if (id !== card && typeOf(other).behaviour !== "stage") avoid.push({ ...screen(boxOf(other, this.nodes)), weight: ends.has(id) ? 4 : 1 });
      const marks = []; // every eighth point of the card's own lines (one in about 16 units) and three across each label: the lists should not hide them
      for (const line of [...focus.gets, ...focus.gives]) {
        (this.mapping.points.get(line.id) ?? []).forEach((p, at) => at % 8 === 0 && marks.push({ x: this.view.x + p.x * zoom, y: this.view.y + p.y * zoom }));
        const pill = this.mapping.pills.get(line.id); // and its label: three marks across it
        if (pill) for (const across of [-28, 0, 28]) marks.push({ x: this.view.x + pill.x * zoom + across, y: this.view.y + pill.y * zoom });
      }
      const rect = { ...screen({ x, y, width, height }), avoid, marks };
      const middle = (rect.left + rect.right) / 2;
      avoid.push({ left: middle - 64, right: middle + 64, top: rect.bottom, bottom: rect.bottom + 48, weight: 20 }); // the bar under the selected card (Edit, Delete, the menu) is its own: never covered
      this.details.show(cardDetailsOf(card, this.mapping.model.lines, this.nodes, words, (id) => this.mapping.validity.lines.get(id)), rect);
      return;
    }
    if (!line || !at) return this.details.hide();
    this.details.show(detailsOf(line, this.nodes, { nameOf: displayName, settingOf: settingLabelOf }, this.mapping.validity.lines.get(line.id)), { x: this.view.x + at.x * this.view.zoom + 16, y: this.view.y + at.y * this.view.zoom + 16 });
  }

  /** Give the focus to the line with this id (after a redraw made its group anew). */
  #focusLine(id) {
    this.edgeLayer.querySelector(`.ge-mapline[data-mapping-id="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
  }

  /** The two clips a line is drawn through: the free part of the canvas and the part the cards cover (edge-cover.js). */
  #createCover(number) {
    const clip = (name) => {
      const el = svg("clipPath", { id: `ge-clip-${name}-${number}` });
      this.edgeLayer.append(el);
      return el;
    };
    return { free: clip("free"), covered: clip("covered") };
  }

  /** The rectangles of the cards (a stage is a frame, not a card: the lines of its actions run over it) in the two clips. */
  #drawCover() {
    const cards = [...this.nodes.values()].filter((node) => typeOf(node).behaviour !== "stage").map((node) => boxOf(node, this.nodes));
    this.covered = coveredRects(cards);
    this.cover.covered.replaceChildren(...this.covered.map((r) => svg("rect", { x: r.x, y: r.y, width: r.width, height: r.height })));
    this.cover.free.replaceChildren(svg("path", { d: freeAreaPath(this.covered), "clip-rule": "evenodd" }));
  }

  #markers() {
    const defs = svg("defs");
    for (const kind of ["pass", "error", EDGE_KINDS.mapping.cssName()]) {
      const marker = svg("marker", { id: `ge-arrow-${kind}`, viewBox: "0 0 10 10", refX: "9", refY: "5", markerUnits: "userSpaceOnUse", markerWidth: "10", markerHeight: "10", orient: "auto" });
      marker.append(svg("path", { d: "M 0 1 L 9 5 L 0 9 z", class: `ge-arrow ge-arrow--${kind}` }));
      defs.append(marker);
    }
    // the end of a mapping that does not fit is a cross, not an arrow: another shape, not only another colour
    const cross = svg("marker", { id: "ge-arrow-mapping-unfit", viewBox: "0 0 10 10", refX: "5", refY: "5", markerUnits: "userSpaceOnUse", markerWidth: "10", markerHeight: "10", orient: "auto" });
    cross.append(svg("path", { d: "M 1 1 L 9 9 M 9 1 L 1 9", class: "ge-arrow ge-arrow--unfit" }));
    defs.append(cross);
    return defs;
  }

  /** Put away the list of the selected card for as long as the card stays the one selected: its window was opened, or a drag of a mapping began, and the list stands over the neighbours both are about. The lines stay
   * emphasised; a pick of the card, or of anything else, brings the list back. */
  dismissCardList() {
    if (this.selection?.type !== "node" || this.mapping.listOff === this.selection.id) return;
    this.mapping.listOff = this.selection.id;
    this.#placeDetails();
  }

  /** Select one node or connection (or nothing); `multi` keeps a frame's selection of several nodes. */
  select(selection, { multi = null } = {}) {
    this.selection = selection;
    this.mapping.listOff = null; // a pick, also of the card that is selected, brings its list back
    if (this.pointedRow) {
      this.pointedRow = false;
      clearTimeout(this.unpointTimer);
      this.pointedLine = null;
    }
    this.mapping.brokenOpen = null; // anything picked, or nothing, puts the broken references of a node away: they are shown only for as long as the badge was pressed and nothing else was
    this.multi = multi ?? new Set(selection?.type === "node" ? [selection.id] : []);
    this.#paintSelection();
    this.drawEdges();
    if (selection?.type === "mapping") this.#focusLine(selection.id); // the line is the thing that was picked: the keys go to it
  }

  #paintSelection() {
    this.viewport.classList.toggle("has-multi", this.multi.size > 1); // several selected: no bar on each of them
    for (const [id, el] of this.elements) el.classList.toggle("is-selected", this.multi.has(id));
  }

  // ── the bar of a connection: a bin and a pencil, shown on hover and while it is selected ──

  #createEdgeBar() {
    const bar = document.createElement("div");
    bar.className = "ge-edge-bar";
    bar.hidden = true;
    const button = (className, label, content) => {
      const el = document.createElement("button");
      el.type = "button";
      el.className = className;
      el.setAttribute("aria-label", label);
      el.title = label;
      el.append(content);
      return el;
    };
    // a submenu of the pencil: centred below the bar, so the bar itself keeps its two buttons (more menus can follow the same way)
    const styles = document.createElement("span");
    styles.className = "ge-edge-bar__submenu";
    styles.hidden = true;
    const choices = document.createElement("span");
    choices.className = "ge-edge-bar__choices";
    styles.append(choices);
    for (const [value, label] of Object.entries(EDGE_STYLES)) {
      const choice = button("icon-button icon-button--sm ge-edge-bar__style", label, icon(`line-${value}`)); // a pictogram, its name is the tooltip
      choice.dataset.style = value;
      choices.append(choice);
    }
    const pencil = button("icon-button icon-button--sm ge-edge-bar__pencil", t("editor.canvas.change_line_style"), icon("pencil"));
    const bin = button("icon-button icon-button--sm is-danger ge-edge-bar__bin", t("editor.canvas.delete_connection"), icon("trash"));
    bar.append(pencil, bin, styles);
    bar.addEventListener("click", (event) => {
      const id = bar.dataset.edgeId;
      const edge = this.edges.get(id);
      if (!edge) return;
      if (event.target.closest(".ge-edge-bar__bin")) {
        this.hoverEdgeId = null;
        this.handlers.onEdgeDelete?.(id);
      } else if (event.target.closest(".ge-edge-bar__pencil")) {
        styles.hidden = !styles.hidden;
        this.#placeBar();
      } else if (event.target.closest(".ge-edge-bar__style")) {
        styles.hidden = true;
        this.handlers.onEdgeStyle?.(edge, event.target.closest(".ge-edge-bar__style").dataset.style);
      }
    });
    bar.addEventListener("pointerenter", () => {
      clearTimeout(this.hideTimer);
      this.barHovered = true;
    });
    bar.addEventListener("pointerleave", () => {
      this.barHovered = false;
      this.#scheduleHide(); // off the bar and not on its line (that one takes the timer back): it goes, unless its connection is selected
    });
    bar.addEventListener("focusin", () => this.#placeBar());
    bar.addEventListener("focusout", () => setTimeout(() => this.#placeBar())); // focus has moved on by then: the bar stays only for keys still on it
    this.world.append(bar);
    return bar;
  }

  /** The pointer moved over the canvas: a connection under it (or its bar) is the one to show the bar for. */
  #trackEdge(event) {
    if (this.readOnly || this.gesture || this.mapping.on) {
      this.hoverEdgeId = null; // no hover is kept through a drag: the bar would be there again, stale, when it ends
      return;
    } // in Mapping the connections of the flow have no bar
    const edge = event.target.closest(".ge-edge");
    if (edge) {
      clearTimeout(this.hideTimer);
      if (this.hoverEdgeId !== edge.dataset.edgeId) {
        this.hoverEdgeId = edge.dataset.edgeId;
        this.hoverAt = this.#toWorld(event); // the bar sits on the stretch of the line the pointer is on
        this.#placeBar();
      }
    } else if (!event.target.closest(".ge-edge-bar")) {
      this.#leaveEdge();
    }
  }

  /** The pointer left the connection: the bar stays a moment, so the pointer can reach it. */
  #leaveEdge() {
    if (!this.hoverEdgeId) return;
    this.#scheduleHide();
  }

  #scheduleHide() {
    clearTimeout(this.hideTimer);
    this.hideTimer = setTimeout(() => {
      this.hoverEdgeId = null;
      this.#placeBar();
    }, 250);
  }

  /** Show the bar on its connection, near the middle and clear of the cards (the hovered one, else the selected one), or hide it. */
  #placeBar() {
    const bar = this.edgeBar;
    if (!bar) return;
    const focused = Boolean(bar.querySelector(":focus-visible")); // keys on the bar (a click's focus is no reason to stay)
    const id = this.mapping.on ? null : edgeBarTarget({ hoverId: this.hoverEdgeId, selectedId: this.selection?.type === "edge" ? this.selection.id : null, menuId: bar.dataset.edgeId, menuHovered: this.barHovered, focused }); // edge-bar-model.js
    const edge = id ? this.edges.get(id) : null;
    const line = edge && !this.gesture ? this.edgeLayer.querySelector(`.ge-edge[data-edge-id="${CSS.escape(id)}"] .ge-edge__line`) : null;
    if (!line) {
      bar.hidden = true;
      bar.querySelector(".ge-edge-bar__submenu").hidden = true;
      return;
    }
    if (bar.dataset.edgeId !== id) bar.querySelector(".ge-edge-bar__submenu").hidden = true;
    bar.dataset.edgeId = id;
    const total = line.getTotalLength();
    const near = this.hoverEdgeId === id && this.hoverAt ? nearestLength(total, (at) => line.getPointAtLength(at), this.hoverAt) : null;
    const place = line.getPointAtLength(barStop(total, (at) => covers(this.covered, line.getPointAtLength(at)), near, BAR_REACH / this.view.zoom)); // not over a card
    bar.style.left = `${place.x}px`;
    bar.style.top = `${place.y}px`;
    bar.style.setProperty("--ge-inverse-zoom", String(1 / this.view.zoom)); // the bar keeps its size when the canvas zooms
    const { styles } = kindOfEdge(edge); // the line styles this kind of connection offers (edge-kinds.js)
    bar.querySelector(".ge-edge-bar__pencil").hidden = styles.length < 2;
    for (const choice of bar.querySelectorAll(".ge-edge-bar__style")) {
      choice.hidden = !styles.includes(choice.dataset.style);
      choice.setAttribute("aria-pressed", String((edge.style || "curved") === choice.dataset.style));
    }
    bar.hidden = false;
  }

  // ── view (pan / zoom) ──────────────────────────────────────────────

  #applyView() {
    const { x, y, zoom } = this.view;
    this.world.style.transform = `translate(${x}px, ${y}px) scale(${zoom})`;
    this.world.style.setProperty("--ge-inverse-zoom", String(1 / zoom)); // bars under the nodes keep their size
    this.#placeBar();
    this.#placeDetails();
    this.handlers.onZoom?.(zoom);
  }

  /** Canvas coordinates of a pointer position. */
  #toWorld(event) {
    const rect = this.viewport.getBoundingClientRect();
    return { x: (event.clientX - rect.left - this.view.x) / this.view.zoom, y: (event.clientY - rect.top - this.view.y) / this.view.zoom };
  }

  zoomBy(factor, anchor = null) {
    const rect = this.viewport.getBoundingClientRect();
    const px = anchor ? anchor.x : rect.width / 2;
    const py = anchor ? anchor.y : rect.height / 2;
    const zoom = Math.min(MAX_ZOOM, Math.max(this.minZoom, this.view.zoom * factor));
    const ratio = zoom / this.view.zoom;
    this.view = { x: px - (px - this.view.x) * ratio, y: py - (py - this.view.y) * ratio, zoom };
    this.#applyView();
  }

  /** Pan (not zoom) just enough to bring a node fully into view. */
  reveal(node) {
    const rect = this.viewport.getBoundingClientRect();
    const { x, y } = originOf(node, this.nodes);
    const { width, height } = sizeOf(node);
    const margin = 32;
    const { zoom } = this.view;
    const fix = (start, size, offset, extent) => {
      const low = start * zoom + offset;
      const high = (start + size) * zoom + offset;
      if (low < margin) return offset + (margin - low);
      if (high > extent - margin) return offset - (high - (extent - margin));
      return offset;
    };
    this.view = { ...this.view, x: fix(x, width, this.view.x, rect.width), y: fix(y, height, this.view.y, rect.height) };
    this.#applyView();
  }

  /**
   * Zoom and move so everything is visible (never zooms in beyond 100%). With `floor` it does not
   * zoom out below that: a wider graph then starts at its left edge and is panned, instead of
   * becoming too small to read.
   */
  fit({ floor = 0 } = {}) {
    const rect = this.viewport.getBoundingClientRect();
    if (this.nodes.size === 0 || rect.width === 0) return;
    let [minX, minY, maxX, maxY] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const node of this.nodes.values()) {
      const { x, y } = originOf(node, this.nodes);
      const { width, height } = sizeOf(node);
      [minX, minY, maxX, maxY] = [Math.min(minX, x), Math.min(minY, y), Math.max(maxX, x + width), Math.max(maxY, y + height)];
    }
    const margin = 48;
    const zoom = Math.min(1, MAX_ZOOM, (rect.width - 2 * margin) / (maxX - minX), (rect.height - 2 * margin) / (maxY - minY));
    this.view = { zoom: Math.max(this.minZoom, floor, zoom), x: 0, y: 0 };
    this.view.x = Math.max(margin - minX * this.view.zoom, (rect.width - (maxX - minX) * this.view.zoom) / 2 - minX * this.view.zoom);
    this.view.y = (rect.height - (maxY - minY) * this.view.zoom) / 2 - minY * this.view.zoom;
    this.#applyView();
  }

  #onWheel(event) {
    if (event.target.closest?.(".ge-mapline-details")) return; // the details scroll when they are long, they do not zoom the canvas
    event.preventDefault();
    const rect = this.viewport.getBoundingClientRect();
    this.zoomBy(event.deltaY < 0 ? 1.1 : 1 / 1.1, { x: event.clientX - rect.left, y: event.clientY - rect.top });
  }

  // ── pointer gestures ───────────────────────────────────────────────

  #onPointerDown(event) {
    if (this.gesture) return;
    if (event.target.closest?.(".ge-mapline-details")) return; // the details are a panel of their own, not a place of the canvas
    if (!this.readOnly && event.button === 2) {
      event.preventDefault();
      // the right button drags the view, wherever it is; pressed and released on a node without moving it opens the node's menu
      return this.#startPan(event, null, { grab: true, contextNode: event.target.closest(".ge-node") });
    }
    if (event.button !== 0) return;
    if (this.readOnly) {
      if (event.target.closest("button, input, select, a")) return;
      return this.#startPan(event, event.target.closest(".ge-node")); // a click on a node activates it (see #onPointerUp)
    }
    if (event.target.closest(".ge-edge-bar")) return; // its buttons act on click; the bar is no place to pan from
    const grip = event.target.closest(".ge-resize");
    if (grip) return this.#startResize(event, grip);
    // the anchor of a card (Mapping only) starts a drag to the node that takes the value; it is no port and nothing of the flow is made from it
    const anchor = this.mapping.on ? event.target.closest(".ge-anchor") : null;
    if (anchor) return this.#startMap(event, anchor);
    // the ports and connections of the flow belong to Definition: in Mapping a press on them is a press on what is under them (the stylesheet gives them no pointer; this is the guard)
    const port = this.mapping.on ? null : event.target.closest(".ge-port");
    if (port) return this.#startConnect(event, port); // an input as well as an output: a press on a port never moves its node
    if (event.target.closest("button, input, select, a")) return;
    const mapline = this.mapping.on ? this.#lineAt(event) : null;
    if (mapline) {
      this.handlers.onSelect({ type: "mapping", id: mapline.dataset.mappingId });
      return;
    }
    const edge = this.mapping.on ? null : event.target.closest(".ge-edge");
    if (edge) {
      this.handlers.onSelect({ type: "edge", id: edge.dataset.edgeId });
      return;
    }
    const el = event.target.closest(".ge-node");
    if (el) return this.#startMove(event, this.nodes.get(el.dataset.nodeId));
    this.#startMarquee(event);
  }

  #startPan(event, nodeEl = null, { grab = false, contextNode = null } = {}) {
    this.gesture = { type: "pan", pointerId: event.pointerId, startX: event.clientX, startY: event.clientY, origin: { ...this.view }, moved: false, nodeEl, grab, contextNode };
    this.viewport.setPointerCapture(event.pointerId);
  }

  /** A press on a node: it moves (with the other selected nodes, if it is one of them) once the pointer has
   * travelled; a click selects it alone, or with Shift adds it to / takes it out of the selection. */
  #startMove(event, node) {
    if (event.shiftKey) {
      const multi = new Set(this.multi);
      if (!multi.delete(node.id)) multi.add(node.id);
      this.handlers.onSelect(multi.size ? { type: "node", id: multi.has(node.id) ? node.id : [...multi][0] } : null, { keepMulti: multi });
      return;
    }
    const group = this.multi.has(node.id) && this.multi.size > 1;
    if (!group) this.handlers.onSelect({ type: "node", id: node.id });
    // an action travels with its stage when both are selected: only the stage is moved
    const ids = group ? [...this.multi].filter((id) => !this.multi.has(this.nodes.get(id)?.stage_id)) : [node.id];
    const items = ids.map((id) => ({ node: this.nodes.get(id), origin: { x: this.nodes.get(id).x, y: this.nodes.get(id).y } }));
    this.gesture = { type: "move", pointerId: event.pointerId, node, items, group, startX: event.clientX, startY: event.clientY, moved: false };
    this.viewport.setPointerCapture(event.pointerId);
  }

  /** A press on a stage's grip: the stage follows the pointer, never smaller than its actions need. */
  #startResize(event, grip) {
    const node = this.nodes.get(grip.closest(".ge-node").dataset.nodeId);
    this.handlers.onSelect({ type: "node", id: node.id });
    this.viewport.classList.add("is-resizing");
    this.gesture = { type: "resize", pointerId: event.pointerId, node, side: grip.dataset.resize, origin: { width: node.width, height: node.height }, startX: event.clientX, startY: event.clientY, moved: false };
    this.viewport.setPointerCapture(event.pointerId);
    event.preventDefault();
  }

  /** Give a stage a size (not below what its actions need) and redraw it and its connections. */
  #resizeNode(node, width, height) {
    const least = minStageSize(actionsOf(node, this.nodes));
    node.width = Math.max(least.width, width);
    node.height = Math.max(least.height, height);
    this.#updateNode(node, this.elements.get(node.id));
    this.drawEdges();
  }

  /** The stage is exactly as large as its actions need (a double click on a grip). */
  fitToContent(node) {
    const least = minStageSize(actionsOf(node, this.nodes));
    this.#resizeNode(node, least.width, least.height);
    this.handlers.onResized?.(node);
  }

  /** A press on a stage's grip: the arrow keys resize it (Shift: four times as much), Enter or Home fits it to its actions. */
  #onGripKey(event, grip) {
    const node = this.nodes.get(grip.closest(".ge-node").dataset.nodeId);
    const step = event.shiftKey ? RESIZE_STEP * 4 : RESIZE_STEP;
    const grows = { ArrowRight: [step, 0], ArrowLeft: [-step, 0], ArrowDown: [0, step], ArrowUp: [0, -step] }[event.key];
    const side = grip.dataset.resize;
    if (grows) {
      event.preventDefault();
      this.#resizeNode(node, node.width + (side === "s" ? 0 : grows[0]), node.height + (side === "e" ? 0 : grows[1]));
      this.handlers.onResized?.(node);
    } else if (event.key === "Enter" || event.key === "Home") {
      event.preventDefault();
      this.fitToContent(node);
    }
  }

  /** A press on the background: a frame follows the pointer; on release it selects the nodes it touches. */
  #startMarquee(event) {
    const frame = document.createElement("div");
    frame.className = "ge-marquee";
    frame.hidden = true;
    this.viewport.append(frame);
    this.gesture = { type: "marquee", pointerId: event.pointerId, startX: event.clientX, startY: event.clientY, frame, additive: event.shiftKey, moved: false };
    this.viewport.setPointerCapture(event.pointerId);
  }

  #drawMarquee(g, event) {
    const rect = this.viewport.getBoundingClientRect();
    const left = Math.min(g.startX, event.clientX);
    const top = Math.min(g.startY, event.clientY);
    g.box = { left, top, right: Math.max(g.startX, event.clientX), bottom: Math.max(g.startY, event.clientY) };
    Object.assign(g.frame.style, { left: `${left - rect.left}px`, top: `${top - rect.top}px`, width: `${g.box.right - left}px`, height: `${g.box.bottom - top}px` });
    g.frame.hidden = false;
  }

  /** The nodes under a frame: those it touches; a stage (a large container) only when it holds it whole. */
  #nodesInFrame(box) {
    const found = new Set();
    for (const [id, el] of this.elements) {
      const r = el.getBoundingClientRect();
      const touches = r.left < box.right && r.right > box.left && r.top < box.bottom && r.bottom > box.top;
      const whole = r.left >= box.left && r.right <= box.right && r.top >= box.top && r.bottom <= box.bottom;
      if (el.classList.contains("ge-node--stage") ? whole : touches) found.add(id);
    }
    return found;
  }

  #startConnect(event, port) {
    const node = this.nodes.get(port.dataset.nodeId);
    const slot = Number(port.dataset.slot);
    const from = portPoint(node, port.dataset.port, this.nodes, slot);
    const line = svg("path", { class: "ge-edge__line ge-edge__line--draft" });
    this.edgeLayer.append(line);
    // pressed at an input the line is drawn the other way round: it ends at an output that can feed this input
    const reverse = port.dataset.direction === "input";
    this.gesture = { type: "connect", pointerId: event.pointerId, node, port: port.dataset.port, slot, from, reverse, box: boxOf(node, this.nodes), line, direction: port.dataset.direction, startX: event.clientX, startY: event.clientY };
    const start = { node, port: port.dataset.port, direction: port.dataset.direction };
    for (const el of this.viewport.querySelectorAll(reverse ? '.ge-port:not([data-direction="input"])' : '.ge-port:not([data-direction="output"])')) {
      const other = { node: this.nodes.get(el.dataset.nodeId), port: el.dataset.port, direction: el.dataset.direction };
      el.classList.toggle("is-valid", el !== port && canConnectFrom(start, other));
    }
    this.viewport.classList.add("is-connecting");
    this.viewport.setPointerCapture(event.pointerId);
    event.preventDefault();
  }

  #onPointerMove(event) {
    this.#trackEdge(event);
    const g = this.gesture;
    if (!g || event.pointerId !== g.pointerId) return;
    if (g.type === "connect") {
      const to = this.#toWorld(event);
      const kind = kindOfPort(g.port);
      g.line.setAttribute("d", g.reverse ? edgePath(to, g.from, g.box, g.box, { routed: false, kind }) : edgePath(g.from, to, g.box, g.box, { routed: false, kind }));
      const over = document.elementFromPoint(event.clientX, event.clientY)?.closest(".ge-port.is-valid");
      this.viewport.querySelectorAll(".ge-port.is-hover").forEach((el) => el.classList.toggle("is-hover", el === over));
      over?.classList.add("is-hover");
      return;
    }
    if (g.type === "map") return this.#moveMap(g, event);
    const dx = event.clientX - g.startX;
    const dy = event.clientY - g.startY;
    if (!g.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
    g.moved = true;
    if (g.type === "pan") {
      if (g.grab) this.viewport.classList.add("is-panning");
      this.view = { ...g.origin, x: g.origin.x + dx, y: g.origin.y + dy };
      this.#applyView();
    } else if (g.type === "marquee") {
      this.#drawMarquee(g, event);
    } else if (g.type === "resize") {
      const [wide, tall] = [g.side !== "s", g.side !== "e"];
      this.#resizeNode(g.node, g.origin.width + (wide ? dx / this.view.zoom : 0), g.origin.height + (tall ? dy / this.view.zoom : 0));
    } else {
      for (const { node, origin } of g.items) this.#moveNode(node, origin.x + dx / this.view.zoom, origin.y + dy / this.view.zoom);
      this.#snap(g, event.altKey);
    }
  }

  /**
   * A dragged node settles level with a port it is connected to (so the line between them is straight) when it comes
   * within a few pixels; a thin dashed guide shows the alignment. Alt switches it off. The nodes moved together keep their
   * distances: the primary node decides.
   */
  #snap(g, off) {
    this.#guide(null);
    if (off) return;
    const moving = new Set(g.items.map((item) => item.node.id));
    const threshold = SNAP_DISTANCE / this.view.zoom;
    // the ports it is connected to come first: with equally near candidates a connected one wins
    const pairs = [...this.#levelPairs(g.node, moving), ...slotPairs(g.node, this.nodes)];
    const hit = snapY(pairs, threshold);
    // a tool hanging below its agent settles on the edges and gaps of its level like any node (card #297)
    const box = boxOf(g.node, this.nodes);
    const candidates = snapCandidates(g.node, this.nodes, moving);
    const aligned = snapToNodes(box, candidates, threshold, hit ? hit.delta : null);
    // equal gaps (stage 2) only where they are strictly nearer than an edge alignment or a connected port: one snap per direction
    const beaten = { x: aligned.x ? Math.abs(aligned.x.delta) : null, y: aligned.y ? Math.abs(aligned.y.delta) : hit ? Math.abs(hit.delta) : null };
    const spaced = snapSpacing(box, candidates, threshold, beaten);
    const dx = spaced.x ? spaced.x.delta : aligned.x ? aligned.x.delta : 0;
    const dy = spaced.y ? spaced.y.delta : aligned.y ? aligned.y.delta : hit ? hit.delta : 0;
    if (dx !== 0 || dy !== 0) for (const { node } of g.items) this.#moveNode(node, node.x + dx, node.y + dy);
    if (!aligned.y && !spaced.y && hit) this.#guide(pairs.find((pair) => pair.other === hit.y));
    if (aligned.x && !spaced.x) this.#alignGuide("x", aligned.x);
    if (aligned.y && !spaced.y) this.#alignGuide("y", aligned.y);
    for (const axis of ["x", "y"]) if (spaced[axis]) this.#gapMarkers(axis, spaced[axis]);
  }

  /** The markers of equal gaps: in each gap a short segment along the axis with a tick across at both ends. */
  #gapMarkers(axis, hit) {
    const tick = 5 / this.view.zoom;
    for (const { from, to, at } of hit.gaps) {
      const [a, b] = from < to ? [from, to] : [to, from];
      const line = axis === "x" ? `M ${a} ${at} L ${b} ${at}` : `M ${at} ${a} L ${at} ${b}`;
      const ticks = axis === "x"
        ? `M ${a} ${at - tick} L ${a} ${at + tick} M ${b} ${at - tick} L ${b} ${at + tick}`
        : `M ${at - tick} ${a} L ${at + tick} ${a} M ${at - tick} ${b} L ${at + tick} ${b}`;
      // the segment is dashed like the other guides; the ticks at its ends are short and solid so they stay crisp
      this.edgeLayer.append(svg("path", { class: "ge-gap", d: line }), svg("path", { class: "ge-gap-tick", d: ticks }));
    }
  }

  /** The guide of an alignment on one axis: a vertical line for a shared x, a horizontal one for a shared y. */
  #alignGuide(axis, hit) {
    const at = axis === "x" ? { x1: hit.at, x2: hit.at, y1: hit.from - 24, y2: hit.to + 24 } : { y1: hit.at, y2: hit.at, x1: hit.from - 24, x2: hit.to + 24 };
    this.edgeLayer.append(svg("line", { class: "ge-align", ...at }));
  }

  /** For each connection of `node` to a node that stays put (also its own stage, whose points no longer follow it): the height of its port, of the other port, and where both are. */
  #levelPairs(node, moving) {
    const pairs = [];
    for (const edge of this.edges.values()) {
      if (!kindOfEdge(edge).levelsPorts) continue; // a tool hangs below its agent: its ports are not levelled with the others
      const ends = edge.source_id === node.id ? ["source", "target"] : edge.target_id === node.id ? ["target", "source"] : null;
      if (!ends) continue;
      const other = this.nodes.get(edge[`${ends[1]}_id`]);
      // the actions of a stage move with it: aligning a stage with their ports would always match
      if (!other || moving.has(other.id) || other.stage_id === node.id) continue;
      const mine = portPoint(node, edge[`${ends[0]}_port`], this.nodes, edge[`${ends[0]}_slot`]);
      const theirs = portPoint(other, edge[`${ends[1]}_port`], this.nodes, edge[`${ends[1]}_slot`]);
      pairs.push({ own: mine.y, other: theirs.y, from: mine.x, to: theirs.x });
    }
    return pairs;
  }

  /** Show (or, given null, remove) the guide line of an alignment. */
  #guide(pair) {
    this.edgeLayer.querySelectorAll(".ge-guide, .ge-align, .ge-gap, .ge-gap-tick").forEach((line) => line.remove());
    if (!pair) return;
    const [left, right] = [Math.min(pair.from, pair.to) - 24, Math.max(pair.from, pair.to) + 24];
    this.edgeLayer.append(svg("line", { class: "ge-guide", x1: left, x2: right, y1: pair.other, y2: pair.other }));
  }

  #onPointerUp(event) {
    const g = this.gesture;
    if (!g || event.pointerId !== g.pointerId) return;
    if (g.type === "map") return this.#endMap(g, event);
    if (g.type === "connect") {
      const target = document.elementFromPoint(event.clientX, event.clientY)?.closest(".ge-port.is-valid");
      this.#cancelGesture();
      if (!target) this.#released(g, event);
      if (target) {
        const other = this.nodes.get(target.dataset.nodeId);
        const slots = { source_slot: g.slot, target_slot: Number(target.dataset.slot) };
        // stored in the normal direction, whichever end was pressed: source = the output, target = the input
        if (g.reverse) this.handlers.onConnect(other, target.dataset.port, g.node, g.port, { source_slot: slots.target_slot, target_slot: slots.source_slot });
        else this.handlers.onConnect(g.node, g.port, other, target.dataset.port, slots);
      }
      return;
    }
    this.gesture = null;
    this.viewport.releasePointerCapture?.(event.pointerId);
    this.viewport.classList.remove("is-panning");
    this.#guide(null);
    this.viewport.classList.remove("is-resizing");
    if (this.mapping.on && g.moved && (g.type === "move" || g.type === "resize")) this.drawEdges(); // the drawing of the drop: the grid is worked out once, now that no gesture is going on
    if (g.type === "resize") {
      if (g.moved) this.handlers.onResized?.(g.node);
      return;
    }
    if (g.type === "marquee") return this.#endMarquee(g);
    if (g.type === "pan" && !g.moved && g.nodeEl) {
      this.focusNode(g.nodeEl.dataset.nodeId);
      this.handlers.onOpen?.(this.nodes.get(g.nodeEl.dataset.nodeId));
    } else if (g.type === "pan" && !g.moved && g.grab && g.contextNode) {
      this.handlers.onNodeMenu?.(this.nodes.get(g.contextNode.dataset.nodeId), { x: event.clientX, y: event.clientY });
    } else if (g.type === "pan" && !g.moved && !g.grab) this.handlers.onSelect(null);
    if (g.type === "move" && g.moved) for (const { node } of g.items) this.handlers.onMoved(node);
    // a click on one node of a selection of several selects that node alone
    if (g.type === "move" && !g.moved && g.group) this.handlers.onSelect({ type: "node", id: g.node.id });
  }

  // ── the drag from an anchor (Mapping view) ─────────────────────────

  /** A press on the anchor of a card: a dotted line follows the pointer; the cards that have a place for a value are marked, the others are dimmed. */
  #startMap(event, anchor) {
    const node = this.nodes.get(anchor.dataset.nodeId);
    if (!node) return undefined;
    this.dismissCardList(); // the list of a selected card must not stand between the anchor and the card it is dropped on
    const box = anchor.getBoundingClientRect();
    const from = this.#toWorld({ clientX: box.left + box.width / 2, clientY: box.top + box.height / 2 });
    const line = svg("path", { class: "ge-mapline__line ge-mapline__line--draft", d: `M ${from.x} ${from.y} L ${from.x} ${from.y}` });
    this.edgeLayer.append(line);
    const targets = this.handlers.onMapTargets?.(node) ?? new Set();
    for (const [id, el] of this.elements) {
      // a stage is a frame: it takes a value only into the inputs of a guard attached to it (ADR-177 P7), and is neither marked nor dimmed otherwise
      if (id === node.id || (typeOf(this.nodes.get(id)).behaviour === "stage" && !targets.has(id))) continue;
      el.classList.add(targets.has(id) ? "is-map-target" : "is-map-refused");
    }
    this.viewport.classList.add("is-mapping-drag");
    this.gesture = { type: "map", pointerId: event.pointerId, node, from, line, targets, startX: event.clientX, startY: event.clientY, moved: false };
    this.viewport.setPointerCapture(event.pointerId);
    event.preventDefault();
    return undefined;
  }

  #moveMap(g, event) {
    if (!g.moved && Math.hypot(event.clientX - g.startX, event.clientY - g.startY) < DRAG_THRESHOLD) return;
    g.moved = true;
    const to = this.#toWorld(event);
    g.line.setAttribute("d", `M ${g.from.x} ${g.from.y} L ${to.x} ${to.y}`);
    const over = document.elementFromPoint(event.clientX, event.clientY)?.closest(".ge-node");
    this.viewport.querySelectorAll(".ge-node.is-map-over").forEach((el) => el !== over && el.classList.remove("is-map-over"));
    if (over && over.dataset.nodeId !== g.node.id) over.classList.add("is-map-over");
  }

  /** Released: on another card the editor is asked for the picker with that card as the target; without a drag (a press on the anchor) with the target still to choose; elsewhere nothing happens. */
  #endMap(g, event) {
    const over = document.elementFromPoint(event.clientX, event.clientY)?.closest(".ge-node");
    this.#cancelGesture();
    if (!g.moved) return this.handlers.onMapFrom?.(g.node);
    const target = over ? this.nodes.get(over.dataset.nodeId) : null;
    if (target && target.id !== g.node.id && (typeOf(target).behaviour !== "stage" || g.targets.has(target.id))) this.handlers.onMapDrop?.({ source: g.node, target, point: { x: event.clientX, y: event.clientY } });
    return undefined;
  }

  #clearMap(g) {
    g.line.remove();
    this.viewport.classList.remove("is-mapping-drag");
    this.viewport.querySelectorAll(".is-map-target, .is-map-refused, .is-map-over").forEach((el) => el.classList.remove("is-map-target", "is-map-refused", "is-map-over"));
  }

  /** A line dragged from a port and released on the empty canvas (or an empty stretch of a stage): the editor opens the menu of what can be connected there. */
  #released(g, event) {
    if (this.readOnly || Math.hypot(event.clientX - g.startX, event.clientY - g.startY) < RELEASE_MIN) return;
    const over = document.elementFromPoint(event.clientX, event.clientY);
    if (!over || !this.viewport.contains(over) || over.closest(".ge-port, .ge-edge-bar, button, input")) return;
    const el = over.closest(".ge-node");
    if (el && !el.classList.contains("ge-node--stage")) return; // released on a node (not on a port that fits): nothing happens, as before
    this.handlers.onConnectRelease?.({
      node: g.node,
      port: g.port,
      slot: g.slot,
      direction: g.direction,
      point: { x: event.clientX, y: event.clientY },
      world: this.#toWorld(event),
      stageId: el?.dataset.nodeId ?? null,
    });
  }

  #endMarquee(g) {
    g.frame.remove();
    if (!g.moved) {
      if (!g.additive) this.handlers.onSelect(null); // a click on the background selects nothing
      return;
    }
    const found = this.#nodesInFrame(g.box);
    const multi = g.additive ? new Set([...this.multi, ...found]) : found;
    const first = [...multi][0];
    this.handlers.onSelect(first ? { type: "node", id: first } : null, { keepMulti: multi });
  }

  #cancelGesture() {
    const g = this.gesture;
    if (!g) return;
    this.gesture = null;
    this.viewport.classList.remove("is-panning");
    this.#guide(null);
    this.viewport.classList.remove("is-resizing");
    if (g.type === "resize") this.#resizeNode(g.node, g.origin.width, g.origin.height);
    if (g.type === "marquee") g.frame.remove();
    if (g.type === "map") this.#clearMap(g);
    if (g.type === "connect") {
      g.line.remove();
      this.viewport.classList.remove("is-connecting");
      this.viewport.querySelectorAll(".ge-port.is-valid, .ge-port.is-hover").forEach((el) => el.classList.remove("is-valid", "is-hover"));
    }
  }

  /** Move a node; an action stays inside its stage and makes the stage grow if needed. */
  #moveNode(node, x, y) {
    if (node.stage_id) {
      Object.assign(node, clampInStage(x, y));
      const stage = this.nodes.get(node.stage_id);
      Object.assign(stage, fitStage(stage, actionsOf(stage, this.nodes)));
      this.#updateNode(stage, this.elements.get(stage.id));
    } else {
      node.x = x;
      node.y = y;
    }
    this.#updateNode(node, this.elements.get(node.id));
    this.drawEdges();
  }

  /** Arrow keys nudge the focused node; Delete removes it. */
  #onKeydown(event) {
    if (event.key === "Escape" && this.mapping.on && !this.readOnly && this.selection?.type === "node" && !event.target.closest?.("input, select, textarea")) {
      event.preventDefault(); // in Mapping Escape lets go of the selected card: the lines are as they were
      this.handlers.onSelect?.(null);
      return;
    }
    const mapline = this.readOnly ? null : event.target.closest?.(".ge-mapline");
    if (mapline) return this.#onLineKey(event, mapline);
    const grip = event.target.closest?.(".ge-resize");
    if (grip) {
      if (!this.readOnly) this.#onGripKey(event, grip);
      return;
    }
    const el = event.target.closest?.(".ge-node");
    if (!el || event.target.closest("input, select, button")) return;
    const node = this.nodes.get(el.dataset.nodeId);
    if (this.readOnly) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        this.handlers.onOpen?.(node);
      }
      return;
    }
    if (this.mapping.on && event.key.toLowerCase() === "m" && !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey) {
      event.preventDefault(); // M: map a value from this node, the route to the picker without a drag
      this.handlers.onMapFrom?.(node);
      return;
    }
    if (this.mapping.on && event.key === " " && !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey) {
      event.preventDefault(); // Space: select the card (Enter opens its settings); its lists are then the next thing the keys reach
      if (!(this.selection?.type === "node" && this.selection.id === node.id)) this.handlers.onSelect({ type: "node", id: node.id });
      this.details?.focusRow(0);
      return;
    }
    const step = event.shiftKey ? NUDGE * 4 : NUDGE;
    const delta = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key];
    if (delta) {
      event.preventDefault();
      this.#moveNode(node, node.x + delta[0], node.y + delta[1]);
      this.handlers.onMoved(node);
    } else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      this.handlers.onDelete({ type: "node", id: node.id });
    } else if (event.key === "Enter") {
      event.preventDefault();
      this.handlers.onSelect({ type: "node", id: node.id }, { focusInspector: true });
    }
  }

  /** The Remove button of a row of the details of the selected line: the editor takes that reference out of its setting. */
  #removeReference(index) {
    if (this.mapping.brokenOpen) {
      const entry = this.mapping.validity.brokenBy.get(this.mapping.brokenOpen)?.[index];
      if (entry) this.handlers.onMappingRemove?.(entry); // a broken reference is taken out of its setting like any other
      return;
    }
    const line = this.selection?.type === "mapping" ? this.mapping.model.lines.find((l) => l.id === this.selection.id) : null;
    const occurrence = line?.occurrences[index];
    if (occurrence) this.handlers.onMappingRemove?.(occurrence);
  }

  /** The Edit button of a row of the details of the selected line: the editor opens the picker on that reference (`onMappingEdit` gets the occurrence and the button the focus goes back to); for a
   * reference in the place of a guard, the dialog of that place. A broken reference has no line: its row is handed on too, and the editor decides what it can open for it. */
  #editReference(index) {
    if (this.mapping.brokenOpen) {
      const entry = this.mapping.validity.brokenBy.get(this.mapping.brokenOpen)?.[index];
      if (entry) this.handlers.onMappingEdit?.(entry, { returnTo: () => this.details?.editButton(index) ?? this.elements.get(entry.reader) ?? null });
      return;
    }
    const line = this.selection?.type === "mapping" ? this.mapping.model.lines.find((l) => l.id === this.selection.id) : null;
    const occurrence = line?.occurrences[index];
    if (occurrence) this.handlers.onMappingEdit?.(occurrence, { returnTo: () => this.details?.editButton(index) ?? this.edgeLayer.querySelector(`.ge-mapline[data-mapping-id="${CSS.escape(line.id)}"]`) ?? this.elements.get(occurrence.reader) ?? null });
  }

  /** A focused mapping line: Enter or Space selects it (its details open), Delete or Backspace removes its reference (the editor decides which, see `onMappingDelete`), Escape lets go of it;
   * the focus stays on the line. */
  #onLineKey(event, line) {
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      const mapped = this.mapping.model.lines.find((l) => l.id === line.dataset.mappingId);
      if (mapped) this.handlers.onMappingDelete?.(mapped);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      this.handlers.onSelect({ type: "mapping", id: line.dataset.mappingId });
    } else if (event.key === "Escape" && this.selection?.type === "mapping") {
      event.preventDefault();
      this.handlers.onSelect(null);
    }
  }

  focusNode(id) {
    this.elements.get(id)?.focus({ preventScroll: true });
  }
}
