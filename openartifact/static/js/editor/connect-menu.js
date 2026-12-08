/* A line released on the empty canvas opens the "+" menu at the pointer (the same component, add-menu.js, in its anchored
 * mode) with the kinds that can connect to the dragged port. This file is the glue: it asks connect-plan.js what fits,
 * opens the menu and hands the choice to the editor, which makes the node and the connection. */
import { addableIn, typeOf } from "./node-types.js";
import { displayName } from "./geometry.js";
import { candidates, kindsFor } from "./connect-plan.js";
import { t } from "../i18n.js";

export class ConnectMenu {
  /**
   * @param {object} options
   * @param {{openFrom: Function}} options.addMenu the editor's "+" menu (add-menu.js)
   * @param {"pipeline"|"action"} options.scope
   * @param {Map<string, object>} options.nodes
   * @param {(choice: {origin: object, kind: string, stage: object|null}) => void} options.onChoose
   * @param {((node: object) => boolean)|null} [options.canExplore] whether the mapping explorer can be opened at the node the line comes from
   * @param {((node: object) => void)|null} [options.onExplore] open the mapping explorer at that node (it adds no node and no connection)
   */
  constructor({ addMenu, scope, nodes, onChoose, purpose = () => null, canExplore = null, onExplore = null }) {
    this.purpose = purpose;
    this.canExplore = canExplore;
    this.onExplore = onExplore;
    this.addMenu = addMenu;
    this.scope = scope;
    this.nodes = nodes;
    this.onChoose = onChoose;
  }

  /** @param {{node: object, port: string, direction: string, slot: number, point: {x: number, y: number}, world: {x: number, y: number}, stageId: string|null}} origin */
  open(origin) {
    const stage = origin.stageId ? this.nodes.get(origin.stageId) ?? null : null;
    const offered = candidates(origin, kindsFor(this.scope, stage, addableIn(this.scope, this.purpose())), stage);
    const port = typeOf(origin.node).portLabel(origin.port, origin.node);
    // besides the kinds: the mapping explorer at the node the line comes from, so what it leaves can be looked up without adding anything
    const explore = this.onExplore && this.canExplore?.(origin.node) ? this.onExplore : null;
    this.addMenu.openFrom(origin.point, {
      extra: explore ? { label: t("editor.mapping.menu"), hint: t("editor.connect_menu.mapping_hint", { node: displayName(origin.node) }), icon: "tree", onSelect: () => explore(origin.node) } : null,
      types: offered,
      header: t("editor.connect_menu.connects_from", { node: displayName(origin.node), port }),
      emptyText: t("editor.connect_menu.nothing_fits"),
      onPick: (kind) => this.onChoose({ origin, kind, stage }),
    });
  }
}
