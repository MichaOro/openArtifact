/* The kinds of nodes in the editor. The server describes each kind (GET /api/node-types, from its YAML manifest,
 * ADR-054): where it may be used, its ports, settings, menu place and how its card looks (`ui`). A view adds the behaviour
 * of the *kind of kind* (`behaviour`: plain, flow, stage, action, pipeline, output, tool): how it is drawn and connects. What
 * differs between kinds of one behaviour is data in the description, drawn by these views; there is no class per kind. A kind
 * may still get a view of its own with `registerView` (the way an extension would, ADR-014). */
import { icon } from "../components/icons.js";
import { fetchChecked, request } from "../http.js";
import { renderCaption } from "./caption.js";
import { displayConfig } from "./reference-names.js";
import { FUNCTIONS, agentNames, switchCaseUsed } from "./view-functions.js";
import { language, t } from "../i18n.js";
import { isAttachmentTarget } from "./edge-kinds.js";

export { agentNames, switchCaseUsed };
export const HEADER = 44; // stage header height
export const FAILING_PORTS = ["error", "fail"]; // their connections are drawn as failures
export const SLOTS = 3; // attachment points per side of a stage, top to bottom

/** Height of a stage's attachment point: the header, the middle and the bottom part. */
export function slotY(height, slot) {
  return [HEADER / 2, height / 2, height - HEADER / 2][slot];
}

const SLOT_EDGE = 8; // the lowest point keeps this far from the stage's bottom edge
export const PAD = 24; // space between a stage border and its actions
/** The highest an action can sit in a stage (body coordinates, below the header): the drag clamp stops there, a new action goes there, and the stage's top attachment point is level with its port. One number for all three. */
export const FIRST_ROW = PAD / 2;
/**
 * The band between a stage's outer border (its edge) and its inner border (the limit of its actions), the same on all four
 * sides: it is the distance from the stage's top edge to the top of an action in the first row (the header and FIRST_ROW).
 * Actions stay inside the inner border, a stage is never smaller than its actions plus this band, and the connections
 * that loop back run inside the band.
 */
export const STAGE_MARGIN = HEADER + FIRST_ROW;

/**
 * Heights of a stage's three attachment points on one side, top to bottom, from the stage's top. They depend on the
 * stage's height only, never on its actions: the first is level with the port of an action at the very top (FIRST_ROW: the highest
 * an action can sit and where a new one goes), the last with the port of an action dragged as low as it goes without the stage growing, the middle one
 * halfway. So a line from a point to an action in either place is straight, however the other actions sit. The lowest
 * place is an action at the inner border's bottom (STAGE_MARGIN above the stage's bottom edge). `side` is
 * "in" for the left edge (the inputs of the actions) and "out" for the right edge (their On Pass). Every point stays inside
 * the stage.
 */
export function slotHeights(height, side = "in") {
  const view = typeOf("action");
  if (!view) return [0, 1, 2].map((slot) => slotY(height, slot));
  const sample = { kind: "action", x: 0, y: 0 };
  const facing = (side === "in" ? view.inputs : view.outputs)[0]?.name;
  const port = facing ? view.portLocal(sample, facing).y : view.size(sample).height / 2;
  const clamp = (y) => Math.min(Math.max(y, HEADER / 2), height - SLOT_EDGE);
  const top = clamp(STAGE_MARGIN + port);
  const bottom = clamp(Math.max(height - STAGE_MARGIN - view.size(sample).height + port, top));
  return [top, (top + bottom) / 2, bottom];
}

/** The value of a setting of a node: what its `config` holds, else the setting's default (a setting that is not set is its default). */
export function settingValue(node, settings, key) {
  const setting = (settings ?? []).find((s) => s.key === key);
  return node.config?.[key] ?? setting?.default;
}

/** The frame of a stage (ADR-168): what leaves a node of a stage reaches only the nodes of that stage and its end (the same rule as `inside_error` of node_types.py). */
function feedsInside(source, target, targetPort) {
  if (target.kind === "stage") return target.id === source.stage_id && targetPort === "end";
  return target.stage_id === source.stage_id;
}

export class NodeView {
  static kind = null;
  static size = { width: 160, height: 64 };
  static portLabels = false; // write the port names next to the ports
  static icon = null; // an icon of icons.html shown in the card

  /** @param {object} description what the server says about the kind */
  constructor(description) {
    Object.assign(this, description);
    this.ui = description.ui ?? {};
    const groupUsed = FUNCTIONS.group_used[this.ui.group_used_fn];
    if (groupUsed) this.groupUsed = (node, group) => groupUsed(node, group); // a kind that knows when a group of its dialog is in use
  }

  // ── looks ────────────────────────────────────────────────────────

  /** The card's size: a function the manifest names, its `ui.size`, or the behaviour's. */
  size(node) {
    const named = FUNCTIONS.size[this.ui.size_fn];
    if (named) return named(node, this);
    return this.ui.size ?? this.constructor.size;
  }

  /** The name apart from its number: `label` is what the user named (or the definition's name), `number` the system's count of the same
   * action placed more than once in one pipeline (ADR-082), or null. The card draws the number first and muted, the label cut with an ellipsis. */
  nameParts(node) {
    return { label: node.definition_name ?? node.name, number: node.placement_number || null };
  }

  displayName(node) {
    const { label, number } = this.nameParts(node);
    return number ? `${label} #${number}` : label; // the whole name, as menus, dialogs and the references list say it
  }

  /** The small line under the name: the manifest's template or function, else (null: none) the kind's label when the name differs. */
  caption(node, nodes = null) {
    const spec = this.ui.caption;
    // a reference holds the id of a node; the line under the name shows the node's name (reference-names.js), so the id is never read
    const shown = nodes ? { ...node, config: displayConfig(node.config, nodes) } : node;
    if (spec?.template !== undefined) return renderCaption(spec.template, shown);
    if (spec?.fn !== undefined) return FUNCTIONS.caption[spec.fn](shown, this);
    return this.defaultCaption(node);
  }

  defaultCaption(node) {
    return this.displayName(node) === this.label ? null : this.label;
  }

  /** The line under the title in the inspector. */
  subtitle(node, nodes = null) {
    return this.caption(node, nodes) ?? this.label;
  }

  /** Fill the node element; the canvas adds the ports. */
  render(el, node, parts) {
    const text = document.createElement("div");
    text.className = "ge-node__text";
    text.append(parts.name, parts.caption);
    if (this.constructor.icon) el.append(icon(this.constructor.icon, "ge-node__icon"));
    el.append(text);
  }

  // ── ports ────────────────────────────────────────────────────────

  /** Every port of the kind (shown or not), with its direction for dragging. Inputs sit left and outputs
   * right unless the server gives a side (the Tools port of an agent at the bottom, a tool's port on top). */
  ports() {
    return [
      ...this.inputs.map((p) => ({ ...p, direction: "input", side: p.side ?? "left", slot: 0 })),
      ...this.outputs.map((p) => ({ ...p, direction: "output", side: p.side ?? "right", slot: 0 })),
    ];
  }

  /** Whether a port is there for this node: its manifest says when (a function, or a field of the node that must be set). */
  isVisible(node, port) {
    const when = [...this.inputs, ...this.outputs].find((p) => p.name === port)?.visible_when;
    if (!when) return true;
    if (when.setting !== undefined) return settingValue(node, this.settings, when.setting) === when.equals; // the error output (ADR-061)
    return when.fn ? FUNCTIONS.visible[when.fn](node, port) : Boolean(node[when.node]);
  }

  /** Whether the name is written next to the port: the outcomes (On Pass, On Error ...), not the plain input / next. */
  labelled(port) {
    return (this.ui.port_labels ?? this.constructor.portLabels) && !["in", "out"].includes(port.name);
  }

  /** The name of a port; its manifest may take it from the node (a Switch shows the value of the case). */
  portLabel(port, node = null) {
    const own = [...this.inputs, ...this.outputs].find((p) => p.name === port);
    const fromNode = own?.label_from && node ? FUNCTIONS.label[own.label_from](node, port) : null;
    return fromNode ?? own?.label ?? port;
  }

  /** Where a port sits relative to the node's top-left corner: shown ports spread down each side. */
  portLocal(node, port) {
    const { width, height } = this.size(node);
    const own = [...this.inputs, ...this.outputs].find((p) => p.name === port);
    if (own?.side === "top" || own?.side === "bottom") return { x: width / 2, y: own.side === "top" ? 0 : height };
    const input = this.inputs.some((p) => p.name === port) && !this.outputs.some((p) => p.name === port);
    const side = (input ? this.inputs : this.outputs).filter((p) => this.isVisible(node, p.name) && !p.side);
    const index = Math.max(0, side.findIndex((p) => p.name === port));
    return { x: input ? 0 : width, y: (height * (index + 1)) / (side.length + 1) };
  }

  /** Whether a pipeline may hold this kind in a place: `stage` (between the actions of a stage) or `line` (between the stages, ADR-168). A kind
   * that names no place has its own rules (stage, action, pipeline node). */
  sitsIn(place) {
    return (this.pipeline_places ?? []).includes(place);
  }

  // ── rules (mirror node_types.py on the server, which has the last word) ─────────────────

  /** May `source.sourcePort` (a node of this kind) feed `target.targetPort`? */
  canFeed(source, sourcePort, target, targetPort) {
    if (target.id === source.id) return false;
    if (isAttachmentTarget(targetPort)) return false; // only a tool attaches there (ToolView)
    if (source.stage_id) return feedsInside(source, target, targetPort); // a node of a stage keeps to its frame
    if (target.kind === "action") return false;
    if (target.kind === "stage" && targetPort !== "start") return false;
    return !target.stage_id; // nothing outside a stage leads into one: a stage is entered through its start
  }

  // ── inspector ────────────────────────────────────────────────────

  /** Whether the user may rename the node in place. */
  renamable() {
    return true;
  }

  /** What the inspector shows below the title, as building blocks (see inspector.js). */
  sections(node, blocks) {
    if (this.ui.block === "agent") return [blocks.agent(node), blocks.actions(node, { remove: true })];
    return [blocks.settings(node), blocks.actions(node, { remove: !this.fixed })];
  }
}

/** A step that does work and ends in On Pass or On Fail, or branches: Code, HTTP, If, Switch, Agent, ... */
class FlowView extends NodeView {
  static size = { width: 250, height: 84 };
  static portLabels = true;

  subtitle() {
    return this.label;
  }

  /** A port that is not there (an unused Switch case) cannot feed anything. */
  canFeed(source, sourcePort, target, targetPort) {
    return this.isVisible(source, sourcePort) && super.canFeed(source, sourcePort, target, targetPort);
  }
}

class StageView extends NodeView {
  size(node) {
    return { width: node.width, height: node.height };
  }

  defaultCaption() {
    return this.label;
  }

  render(el, node, parts) {
    const header = document.createElement("header");
    header.className = "ge-stage__header";
    const add = document.createElement("button");
    add.type = "button";
    add.className = "icon-button icon-button--sm ge-stage__add";
    add.dataset.stageAdd = "";
    add.setAttribute("aria-haspopup", "menu");
    add.setAttribute("aria-expanded", "false");
    add.setAttribute("aria-label", t("editor.node_types.add_to_stage"));
    add.title = t("editor.node_types.add_to_stage");
    add.append(icon("plus"));
    header.append(parts.caption, parts.name);
    // the shield of its guards (ADR-060) goes before the "+" when it has any (editor/guards.js)
    header.append(add);
    const body = document.createElement("div");
    body.className = "ge-stage__body";
    el.append(header, body);
  }

  /** A stage's start and end serve both sides, and each has three attachment points. */
  ports() {
    const ports = [];
    for (let slot = 0; slot < SLOTS; slot += 1) {
      ports.push({ name: "start", label: t("editor.node_types.start"), direction: "both", side: "left", slot });
      ports.push({ name: "end", label: t("editor.node_types.end"), direction: "both", side: "right", slot });
    }
    return ports;
  }

  /** The points follow the stage's height (`slotHeights`); `nodes` is accepted for the callers that pass it and not needed. */
  portLocal(node, port, slot = 0) {
    return { x: port === "start" ? 0 : node.width, y: slotHeights(node.height, port === "start" ? "in" : "out")[slot] };
  }

  canFeed(source, sourcePort, target, targetPort) {
    if (sourcePort === "start") return target.kind === "action" && target.stage_id === source.id;
    return super.canFeed(source, sourcePort, target, targetPort);
  }

  sections(node, blocks) {
    return [blocks.actions(node, { create: () => blocks.addAction(node), remove: true })];
  }
}

/** A shell in a stage that is linked to an action definition. */
class ActionView extends NodeView {
  defaultCaption(node) {
    return node.definition_id ? this.label : t("editor.node_types.empty_action");
  }

  canFeed(source, sourcePort, target, targetPort) {
    if (target.stage_id) return target.stage_id === source.stage_id; // an action, or an If or a Switch of its own stage
    return target.kind === "stage" && targetPort === "end" && target.id === source.stage_id;
  }

  renamable() {
    return false; // named by its action definition
  }

  sections(node, blocks) {
    return [
      blocks.link(node, t("editor.node_types.definition"), t("editor.node_types.action_2"), t("editor.node_types.not_defined")),
      blocks.settings(node),
      blocks.actions(node, blocks.linkActions(node)),
    ];
  }
}

/** A node of the main line that calls another pipeline. */
class PipelineNodeView extends NodeView {
  defaultCaption(node) {
    return node.definition_id ? this.label : t("editor.node_types.no_pipeline_chosen");
  }

  renamable() {
    return false; // named by the pipeline it calls
  }

  sections(node, blocks) {
    return [blocks.link(node, t("editor.node_types.calls"), t("common.pipeline"), t("editor.node_types.not_chosen")), blocks.actions(node, blocks.linkActions(node))];
  }
}

/** The Trigger: its window has two tabs, the inputs it declares and a dry run of the graph (ADR-086). An Output node has no such tab: it only gives data out. */
class TriggerView extends NodeView {
  static kind = "trigger";

  sections(node, blocks) {
    // an action for guards: a note under the inputs on the values its guard gives it besides (ADR-177)
    return [blocks.triggerTabs(node, [blocks.settings(node), blocks.guardValuesNote(), blocks.actions(node, { remove: !this.fixed })])];
  }
}

class OutputView extends NodeView {
  /** The connectors sit below the name, On Pass above On Fail. */
  portLocal(node, port) {
    return { x: 0, y: port === "fail" ? 84 : 60 };
  }
}

/** A tool of an agent (ADR-040): hangs below an Agent node, attached to its Tools port; no flow ports. */
class ToolView extends NodeView {
  static size = { width: 200, height: 64 };

  subtitle() {
    return this.label;
  }

  canFeed(source, sourcePort, target, targetPort) {
    return target.kind === "agent" && isAttachmentTarget(targetPort);
  }

  /** The name the model calls it by (empty: the node's name). */
  toolName(node) {
    return node.config?.tool_name || node.name;
  }
}

/** The view of each behaviour a manifest may name (the server's `switch` is drawn like any flow kind). */
const BEHAVIOUR_VIEWS = { plain: NodeView, flow: FlowView, switch: FlowView, stage: StageView, action: ActionView, pipeline: PipelineNodeView, output: OutputView, tool: ToolView };

const VIEWS = new Map();

/** Make a view class known for its kind: it replaces the view its behaviour would give (the way an extension adds one, ADR-014). */
export function registerView(View) {
  VIEWS.set(View.kind, View);
}

registerView(TriggerView);

const TYPES = new Map();

/** The view class of a kind: its own, else its behaviour's; a kind with an icon gets it as a static of its class (the card reads it there). */
function viewClassFor(description) {
  const Base = VIEWS.get(description.kind) ?? BEHAVIOUR_VIEWS[description.behaviour] ?? NodeView;
  const glyph = description.ui?.icon;
  return glyph ? class extends Base { static icon = glyph; } : Base;
}

/** The catalogue of the kinds in the page's language, as the server made it at start (`/static/<build>/catalogue/node-types.<lang>.json`): the same
 * for everyone and immutable, so every read after the first is answered by the HTTP cache. The build is the one of this module's own address. */
async function fetchCatalogue() {
  const url = new URL(`../../catalogue/node-types.${language()}.json`, import.meta.url);
  const response = await fetchChecked(url, { credentials: "same-origin" });
  if (!response.ok) throw new Error(`catalogue: ${response.status}`);
  return response.json();
}

/** The description of every kind as `GET /api/node-types` says it: the catalogue with what depends on this instance and person laid over it
 * (`GET /api/node-types/overlay`: the arrangement of a window, why a kind is unavailable, what the limits stored now change). A copy: the catalogue stays as it was read. */
export function mergeNodeTypes(base, overlay) {
  const over = new Map(overlay.map((entry) => [entry.kind, entry]));
  return structuredClone(base).map((description) => {
    const own = over.get(description.kind);
    if (!own) return description;
    const { kind, settings, fields, setting_fields: changed, ...rest } = own;
    let merged = description.settings;
    if (settings) {
      // the saved order of the window, each setting in the area it was put in
      const byKey = new Map(merged.map((setting) => [setting.key, setting]));
      merged = settings.map(({ key, section }) => ({ ...byKey.get(key), section }));
    }
    if (changed) merged = merged.map((setting) => (changed[setting.key] ? { ...setting, ...changed[setting.key] } : setting)); // what the limits stored now change
    return { ...description, ...fields, ...rest, settings: merged };
  });
}

/** Load the kinds and pair each with its view: the catalogue and the overlay (what a person changes, the arrangement of a window), asked for
 * together. */
export async function loadNodeTypes() {
  const [base, overlay] = await Promise.all([fetchCatalogue(), request("/api/node-types/overlay")]);
  for (const description of mergeNodeTypes(base, overlay)) {
    const View = viewClassFor(description);
    TYPES.set(description.kind, new View(description));
  }
}

/** Remember the names of agents (the editor loads them once; the inspector whenever it lists them). */
export function rememberAgents(agents) {
  for (const agent of agents) agentNames.set(agent.id, agent.name);
}

/** The view of a node's kind. */
export function typeOf(nodeOrKind) {
  return TYPES.get(typeof nodeOrKind === "string" ? nodeOrKind : nodeOrKind.kind);
}

/** The fields (`{name, type, description}`) a node leaves as its data when its kind says so (`data_fields` of the manifest: the setting of the
 * type `fields` that defines them, the Hand Over Tool's document, ADR-080; a Code node's Output values, ADR-185); null for a kind that does not declare it. `describe` gives the description of
 * a node's kind (the editor's own by default). */
export function dataFieldsOf(node, describe = typeOf) {
  const key = describe(node)?.data_fields?.setting;
  if (!key) return null;
  const fields = node.config?.[key];
  return (Array.isArray(fields) ? fields : []).filter((f) => f?.name || f?.variable).map((f) => ({ name: f.name || f.variable, type: f.type, description: f.description })); // a row that names only its variable is named like it
}

/**
 * Entries of the "+" menu that are no kinds (`placeholders` in graph/nodes/_menu.yaml, handed to the page by the server):
 * a place held for something that is coming. Choosing one creates nothing.
 */
let PLACEHOLDERS = [];

/** @param {{key: string, label: string, icon: string, group: string, group_index: number, order: number, scopes: string[], soon: boolean}[]} list */
export function setPlaceholders(list) {
  PLACEHOLDERS = Array.isArray(list) ? list : [];
}

/** A placeholder by its key (null when the server declares none of that name). */
export function placeholderOf(key) {
  return PLACEHOLDERS.find((p) => p.key === key) ?? null;
}

/** The placeholders offered in one editor ("pipeline" or "action"), shaped like kinds so the menu can group and search them. */
export function placeholdersIn(scope) {
  return PLACEHOLDERS.filter((p) => p.scopes.includes(scope)).map((p) => ({
    kind: p.key,
    label: p.label,
    icon: p.icon,
    menu_icon: p.icon,
    soon: p.soon,
    placeholder: true,
    menu: { group: p.group, group_index: p.group_index, order: p.order },
  }));
}

/** The kinds that may be added to a pipeline ("pipeline") or an action definition ("action"); in an action of a `purpose`
 * ("pipeline" or "guard", ADR-067) only the kinds that may be used there. */
export function addableIn(scope, purpose = null) {
  return [...TYPES.values()].filter(
    (t) =>
      t.addable &&
      t.scopes.includes(scope) &&
      (scope !== "action" || !purpose || (t.purposes ?? ["pipeline", "guard"]).includes(purpose)) &&
      (scope !== "pipeline" || !t.pipeline_places?.length || t.sitsIn("line")), // a kind of a stage is offered by the "+" of the stage, not by the canvas
  );
}

/** The kinds that sit between the actions of a stage (an If, a Switch; ADR-168), in server order. */
export function addableInStage() {
  return [...TYPES.values()].filter((t) => t.addable && t.scopes.includes("pipeline") && t.sitsIn("stage"));
}

/** Whether a node of this kind is made inside a stage: an action, or a kind that lists the place `stage`. */
export function belongsInStage(kind) {
  return kind === "action" || Boolean(typeOf(kind)?.sitsIn("stage"));
}

/**
 * The kinds of the add menu in their clusters: the cluster and the place in it are the manifest's (`menu`); a kind that
 * has none lands in "More", last. Clusters without a kind are left out.
 * @param {{kind: string, label: string, menu?: {group: string, group_index: number, order: number}|null}[]} types
 * @returns {{group: string, types: {kind: string, label: string}[]}[]}
 */
export function groupAddable(types) {
  const clusters = new Map();
  for (const type of types) {
    const group = type.menu?.group ?? t("editor.node_types.more");
    const rank = type.menu ? type.menu.group_index : Number.MAX_SAFE_INTEGER;
    if (!clusters.has(group)) clusters.set(group, { group, rank, types: [] });
    clusters.get(group).types.push(type);
  }
  return [...clusters.values()]
    .sort((a, b) => a.rank - b.rank)
    .map(({ group, types: inGroup }) => ({ group, types: inGroup.sort((a, b) => (a.menu?.order ?? 0) - (b.menu?.order ?? 0)) }));
}

/**
 * The search of the add menu: the kinds whose name or kind contains the text (ignoring case), each with the cluster it
 * is in, in the order of the clusters. A cluster's name is not a search term: the clusters only help to find your way.
 * @returns {{kind: string, label: string, group: string}[]}
 */
export function searchAddable(types, query) {
  const wanted = query.trim().toLowerCase();
  return groupAddable(types)
    .flatMap(({ group, types: inGroup }) =>
      inGroup.map((t) => ({ kind: t.kind, label: t.label, group, menu_icon: t.menu_icon, ...(t.unavailable ? { unavailable: t.unavailable } : {}), ...(t.placeholder ? { placeholder: true, icon: t.icon, soon: t.soon } : {}) })),
    )
    .filter((t) => !wanted || t.label.toLowerCase().includes(wanted) || t.kind.toLowerCase().includes(wanted));
}
