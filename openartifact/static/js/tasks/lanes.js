/* Adding, renaming, restyling and deleting lanes: the "Add lane" dialog, each lane's menu (Rename,
 * Settings, Delete) and the API calls. Renaming by clicking a lane's name is done by the board
 * (InlineName); both end up in the same request. Only titles and styles change, never the lane's id
 * artifacts carry. */
import { ActionMenu } from "../components/action-menu.js";
import { request } from "../http.js";
import { deleteBlockedReason } from "./lane-rules.js";
import { LANE_TOOLS_SLOT, menuItems } from "./board-parts.js";
import { t } from "../i18n.js";

const lanePath = (status) => `/api/lanes/${encodeURIComponent(status)}`;
const send = (url, method, body) => request(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export const listLanes = () => request("/api/lanes");
export const addLane = (title) => send("/api/lanes", "POST", { title });
/** Change a lane's title and/or style ({title, style}); resolves to the lanes. */
export const updateLane = (status, changes) => send(lanePath(status), "PUT", changes);
export const renameLane = (status, title) => updateLane(status, { title });
/** Put the lanes in this order (statuses, every lane once); resolves to the lanes (ADR-092). */
export const reorderLanes = (order) => send("/api/lanes/order", "POST", { lanes: order });
export const deleteLane = (status) => send(lanePath(status), "DELETE");

export class LaneControls {
  /**
   * @param {object} options
   * @param {import("./board.js").Board} options.board
   * @param {import("../components/form-dialog.js").FormDialog} options.addDialog one field: the title
   * @param {import("../components/confirm-dialog.js").ConfirmDialog} options.confirm
   * @param {import("./card-rules-dialog.js").CardRulesDialog} options.settings
   * @param {(lanes: object[]) => void} options.onLanes shows the lanes the server answered with
   */
  constructor({ board, addDialog, confirm, settings, onLanes }) {
    Object.assign(this, { board, addDialog, confirm, settings, onLanes });
    this.menu = new ActionMenu();
    /** The plan of the slot `openartifact.board.lane-tools` (`planParts`, set once by the page): null until then, which is all the built-in items. */
    this.tools = null;
    board.element.addEventListener("click", (event) => {
      const button = event.target.closest("[data-lane-menu]");
      if (button) this.#openMenu(button);
      const sort = event.target.closest("[data-lane-sort]");
      if (sort) this.#openSettings(sort.closest("[data-lane]").dataset.lane, "sorting"); // the mark of a sorted lane: its sorting, directly (ADR-107)
    });
    board.element.addEventListener("keydown", (event) => {
      const button = event.target.closest?.("[data-lane-menu]");
      if (button && event.key === "ArrowDown" && !this.menu.isOpen) {
        event.preventDefault();
        this.#openMenu(button);
      }
    });
    document.querySelector("[data-add-lane]")?.addEventListener("click", () => this.#openAdd());
  }

  /** Set the plan of the slot `openartifact.board.lane-tools`: the items of a lane's menu in its order (a hidden built-in item is not in it). */
  setTools(parts) {
    this.tools = parts;
  }

  /** Save a title typed into a lane's name (rejects with the server's message). */
  async rename(status, title) {
    this.onLanes(await renameLane(status, title));
    this.board.announce(t("tasks.lanes.lane_renamed_title", { title }));
  }

  /** Save that a lane is folded to its strip or unfolded (a view of the lane: no card changes); the lanes the server answers with are shown. */
  async setCollapsed(status, collapsed) {
    this.onLanes(await updateLane(status, { collapsed }));
  }

  #openMenu(button) {
    const status = button.closest("[data-lane]").dataset.lane;
    const title = this.board.laneTitle(status);
    const disabledReason = deleteBlockedReason(this.board.laneCount(status), this.board.statuses.length);
    const lane = this.board.lanes.get(status);
    // what the header does not show directly (switched off, or too narrow) is still reachable from here: nothing gets lost
    const missing = [];
    if (!this.board.headerShows(status, "add")) {
      missing.push({ label: t("lane.add_artifact"), icon: "plus", onSelect: () => lane.section.querySelector("[data-create-task]").click() });
    }
    if (!this.board.headerShows(status, "collapse")) {
      missing.push({ label: t("lane.collapse"), icon: "chevrons-left", onSelect: () => this.board.toggleCollapse(status) });
    }
    const own = {
      rename: () => ({ label: t("graph_list.rename"), icon: "pencil", onSelect: () => this.board.editLaneName(status) }),
      settings: () => ({ label: t("common.settings"), icon: "settings", onSelect: () => this.#openSettings(status) }),
      delete: () => ({ label: t("common.delete"), icon: "trash", danger: true, disabledReason, onSelect: () => this.#confirmDelete(status, title) }),
    };
    const items = menuItems(LANE_TOOLS_SLOT, this.tools, own, { id: status, title });
    this.menu.toggle(button, [...missing, ...items], t("tasks.lanes.lane_title", { title }));
  }

  #openSettings(status, tab = "rules") {
    this.settings.open({ kind: "lane", id: status, title: this.board.laneTitle(status), hue: this.board.laneHue(status) }, this.board.laneChoices(), { tab });
  }

  #openAdd() {
    this.addDialog.open({
      title: t("index.add_lane"),
      submitLabel: t("index.add_lane"),
      onSubmit: async ({ title }) => {
        const lanes = await addLane(title);
        this.onLanes(lanes);
        this.board.announce(t("tasks.lanes.lane_title_added", { title }));
        const added = lanes.at(-1).id;
        // the dialog gives focus back to the button when it has closed; the new lane takes it afterwards
        this.addDialog.modal.dialog.addEventListener("close", () => this.board.lanes.get(added)?.name.element.focus(), { once: true });
      },
    });
  }

  #confirmDelete(status, title) {
    this.confirm.open({
      message: t("tasks.lanes.delete_lane_subject"),
      subject: title,
      onConfirm: async () => {
        let lanes;
        try {
          lanes = await deleteLane(status);
        } catch (error) {
          if (error.status !== 404) throw error;
          lanes = await listLanes(); // already gone elsewhere: the outcome the user wanted
        }
        this.onLanes(lanes);
        this.board.announce(t("tasks.lanes.lane_title_deleted", { title }));
      },
    });
  }
}
