/* Entry point: wires board, modals, drag & drop and live updates together. */
import { CollapsibleNav } from "../components/collapsible-nav.js";
import { LanePicker } from "../components/lane-picker.js";
import { parentChoices, parentSearch } from "./parent-picker-model.js";
import { draftCard, NEW_CARD, parentChoicesFor, parentTitleOf } from "./create-draft-model.js";
import { uploadAll } from "./workbench-draft-model.js";
import { findFile, uploadBody, uploadUrl, workbenchUrl } from "./workbench-model.js";
import { followWorkbenchLinks } from "../components/markdown.js";
import { isWorkbenchRef } from "../components/workbench-link-model.js";
import { Modal } from "../components/modal.js";
import { ReferencePicker } from "../components/reference-picker.js";
import { ConfirmDialog } from "../components/confirm-dialog.js";
import { CardWatch } from "./card-watch.js";
import { WatchPopover } from "../components/watch-popover.js";
import { deleteWatch, getWatch, putWatch } from "./watch-api.js";
import { KEYS } from "../storage.js";
import { archiveTask, createTask, deleteTask, getPersonalSettings, getTask, listBoardTasks, listRuns, listTasks, placeTask, updateTask } from "./api.js";
import { bodyOmitted, needsFullBody } from "./body-model.js";
import { canShowCard } from "./card-showable-model.js";
import { Board } from "./board.js";
import { positionBetween as pinBetween } from "./pin-model.js";
import { closeCheck, parentsToRefresh } from "./progress-model.js";
import { ArtifactDialog } from "./artifact-dialog.js";
import { CardDragController } from "./dnd.js";
import { ProcessingPanel } from "./processing.js";
import { connectEvents } from "./events.js";
import { AnswerWindow } from "./answer-window.js";
import { ApprovalWindow } from "./approval-window.js";
import { ReplyWindow } from "./reply-window.js";
import { isApproval, isReply } from "./question-model.js";
import { FormDialog } from "../components/form-dialog.js";
import { LaneControls, listLanes, reorderLanes } from "./lanes.js";
import { LaneReorder } from "./lane-order.js";
import { lazyTab, lazyWindow } from "./lazy-parts.js";
import { listFields, replaceFields } from "../artifact-fields/api.js";
import { FieldsEditor } from "../artifact-fields/fields-editor.js";
import { planFieldTypes } from "../artifact-fields/field-types.js";
import { ActionMenu } from "../components/action-menu.js";
import { FieldRail } from "./field-rail.js";
import { ArchiveView } from "./archive-view.js";
import { ChildrenOverlay } from "./children-overlay.js";
import { BoardSearch } from "./board-search.js";
import { recoverAtOpen, startBoard } from "./start-model.js";
import { listStates } from "./state-api.js";
import { listLabels } from "./label-api.js";
import { listSort } from "./sort-api.js";
import { listLaneHeader } from "./lane-header-api.js";
import { LabelPicker } from "./label-picker.js";
import { carriedIds, pickerItems, toggled } from "./label-model.js";
import { stateChoices } from "./state-model.js";
import { registerScreenReader } from "../assistant/screen-registry.js";
import { t, tn } from "../i18n.js";
import { answeredFromDocument, firstDataOf, request, unlessUnchanged } from "../http.js";
import {
  BUILTIN_CARD_ACTIONS,
  BUILTIN_CARD_PARTS,
  BUILTIN_LANE_TOOLS,
  BUILTIN_MENU,
  BUILTIN_TOOLBAR,
  CARD_ACTIONS_SLOT,
  CARD_PARTS_SLOT,
  LANE_TOOLS_SLOT,
  MENU_SLOT,
  TOOLBAR_SLOT,
  menuItems,
  planParts,
} from "./board-parts.js";
import { planDialog } from "./dialog-parts.js";

const board = new Board({ loadTasks: listBoardTasks, renameLane: (status, title) => laneControls.rename(status, title), saveCollapsed: (status, collapsed) => laneControls.setCollapsed(status, collapsed) });
const search = new BoardSearch({ board, root: document.querySelector("[data-board-search-box]") }); // the title and number of a card, never its body (ADR-091)

// ── Actions ───────────────────────────────────────────────────────────

/**
 * Move a task to another lane and/or to another place in its lane: optimistically, then
 * persisted; rolled back if the server refuses. Resolves to success.
 *
 * @param {object} task
 * @param {{status?: string, beforeId?: string|null, position?: number}} placement
 *   beforeId: place before this task, null = end of the lane, undefined = keep (same lane) or
 *   top (other lane). position: the sort key that matches that placement, for the optimistic view.
 */
async function moveTaskTo(task, { status = task.lane_id, beforeId, position } = {}) {
  if (board.locked.has(task.id)) return false;
  const laneChanged = status !== task.lane_id;
  if (!laneChanged && beforeId === undefined) return true;
  const previous = task;
  board.upsert({ ...task, lane_id: status, position: position ?? board.landingPosition(status, task) });
  board.announce(
    laneChanged
      ? t("tasks.main.title_moved_lanetitle", { title: task.title, laneTitle: board.laneTitle(status) })
      : t("tasks.main.moved_to_position", { title: task.title, position: [...board.cards.get(task.id).parentElement.children].indexOf(board.cards.get(task.id)) + 1 }),
  );
  try {
    board.upsert(await placeTask(task.id, { status: laneChanged ? status : undefined, beforeId }));
    return true;
  } catch (error) {
    if (error.status === 404) {
      board.remove(task.id); // deleted elsewhere in the meantime
    } else {
      board.upsert(previous);
      board.showError(t("tasks.main.could_not_move_title_please", { title: task.title }));
    }
    return false;
  }
}

// the settings window is a chunk (loading/registry.js): it loads when it opens (or on intent at the board menu) and is built once, on the markup of this page
const rulesDialog = lazyWindow("rules", (module) => new module.CardRulesDialog(new Modal(document.getElementById("card-rules-modal")), { onSaved: () => board.load() }), ["sortChanged", "laneHeaderChanged"]);
rulesDialog.watch(document.querySelector("[data-board-menu]"));
const laneControls = new LaneControls({
  board,
  addDialog: new FormDialog(new Modal(document.getElementById("add-lane-modal"))),
  confirm: new ConfirmDialog(new Modal(document.getElementById("delete-lane-modal"))),
  settings: rulesDialog,
  onLanes: (lanes) => showLanes(lanes),
});

/** What the lane headers show (ADR-115): the board draws its headers, the open settings show the same set. */
function showLaneHeader(config) {
  board.setHeaderConfig(config);
  rulesDialog.laneHeaderChanged(config);
}

let lanesEvents = 0; // how many board.lanes events came by the stream: each carries every lane as committed, so it is newer than every read asked before it

let lanesDrawn = false; // some read, event or answer of the page's own change has drawn the lanes: the lanes of the first HTML are older than that

/** Draw the lanes everywhere: board, and the open artifact dialog's lane chip and rail. */
function drawLanes(lanes) {
  lanesDrawn = true;
  board.setLanes(lanes);
  if (artifactDialog.modal.isOpen) {
    const status = artifactDialog.currentStatus();
    artifactDialog.setLane(status, board.laneTitle(status), board.laneHue(status));
  }
}

/** Show the lanes of the answer of the page's own change (they carry every lane). It has no order against a read: its change may be committed before or after the read is served. */
function showLanes(lanes) {
  drawLanes(lanes);
}

/** Show the lanes of a board.lanes event of the stream. */
function showLanesEvent(lanes) {
  lanesEvents += 1;
  drawLanes(lanes);
}

let lanesAsked = 0; // how many reads of the lanes were asked: their order
let lanesApplied = 0; // the order of the newest read whose answer was applied

/** Ask for the lanes and show the answer. A read is dropped if a board.lanes event came since it was asked (it is newer than what the server read: it is
 * published after its commit, and the read is asked after the stream opened), or if a read asked after it was applied already. Otherwise it is applied: an
 * older read that answers first stands until the newer one answers. Applying a read, or showing the answer of the page's own change, never stops a read. */
function readLanes() {
  const events = lanesEvents;
  lanesAsked += 1;
  const asked = lanesAsked;
  // an answer that says what the first HTML said is left alone (`unlessUnchanged`)
  return listLanes().then(
    unlessUnchanged("/api/lanes", (lanes) => {
      if (lanesEvents !== events || lanesApplied > asked) return;
      lanesApplied = asked;
      drawLanes(lanes);
    }),
  );
}

// the History and Comments tabs are one chunk ("activity"): it loads when the first card is shown (the card window's tabs read their data then)
const history = lazyTab(
  "activity",
  (module) =>
    new module.HistoryTab({
      root: document.querySelector("[data-history]"),
      badge: document.querySelector("[data-history-count]"),
      confirm: new ConfirmDialog(new Modal(document.getElementById("delete-execution-modal"))),
      commentOf: (id) => comments.commentOf(id),
      onJump: (id) => {
        artifactDialog.openTab("comments"); // the comment shows itself: expands the list over it, scrolls, pulses
        comments.reveal(id);
      },
    }),
  ["load", "handleEvent", "refresh"],
);

const comments = lazyTab(
  "activity",
  (module) =>
    new module.CommentsTab({
      root: document.querySelector("[data-comments]"),
      badge: document.querySelector("[data-comments-count]"),
      confirm: new ConfirmDialog(new Modal(document.getElementById("delete-comment-modal"))),
      onChange: () => history.refresh(), // the History tab shows the first words of a comment, read live
      onReply: (question) => {
        if (!question || !artifactDialog.editing) return;
        // an open question: the answer window (ADR-103: a text and where the new run starts, for a question written before ADR-150), for a yes/no question the small
        // window with Reject and Approve (ADR-105), for a free-text question that carries on in its pipeline the small window with the answer (ADR-150)
        (isApproval(question) ? approvalWindow : isReply(question) ? replyWindow : answerWindow).open(artifactDialog.editing, question);
      },
    }),
  ["load", "handleEvent", "commentOf", "reveal"],
  ["scrollToEnd"],
);

/** The window that answers a question to the user and carries on in another pipeline (ADR-103): the answer shows up as a comment (the event), the new run as an execution. */
const answerWindow = new AnswerWindow({
  modal: new Modal(document.getElementById("answer-modal")),
  confirm: (options) => deleteDialog.open(options), // the question before the window's layout is reset (the shared confirm dialog)
});

/** The window that answers a free-text question and carries on in the pipeline that asked (ADR-150): the answer shows up as a comment (the event), the new run as an execution. */
const replyWindow = new ReplyWindow({
  modal: new Modal(document.getElementById("reply-modal")),
  confirm: (options) => deleteDialog.open(options),
});

/** The window that decides a yes/no question (ADR-105): the decision shows up as a comment (the event), the new run as an execution. */
const approvalWindow = new ApprovalWindow({
  modal: new Modal(document.getElementById("approval-modal")),
  confirm: (options) => deleteDialog.open(options),
});

/** The labels the user defined (ADR-098): kept on the board for the dialog, the rail's field and the open picker follow. */
function showLabelList(labels) {
  board.setLabels(labels);
  if (artifactDialog.modal.isOpen) artifactDialog.showLabels();
  labelPicker.update(pickerItems(labels, artifactDialog.currentLabelIds()));
}

/** Show the card state everywhere: the chips of the cards, and the rail's field of the open dialog (ADR-097). */
function showStates(states) {
  board.setStates(states);
  if (artifactDialog.modal.isOpen) artifactDialog.showState();
}

const labelPicker = new LabelPicker(document.getElementById("create-task-modal"));

const artifactDialog = new ArtifactDialog({
  modal: new Modal(document.getElementById("create-task-modal")),
  states: () => board.states,
  labels: () => board.labels,
  createTask: async (payload) => {
    const task = await createTask(payload);
    board.keepVisible(task.id); // a card the user has just made must not vanish behind the search
    return task;
  },
  updateTask,
  onSaved: (task) => {
    board.upsert(task);
    keepLabelChoice(task.id); // the text was saved while a label save is on its way
  },
  afterCreate: uploadDraftFiles,
  showProblems: (detail) => [fieldRail.showProblems(detail), neededRail.showProblems(detail)].some(Boolean),
  onGone: (task) => {
    board.remove(task.id);
    board.showError(t("tasks.main.title_no_longer_exists", { title: task.title }));
  },
  history,
  comments,
  findByNumber: (number) => board.byNumber(number),
  onReference: (number) => {
    const target = board.byNumber(number);
    if (target) showTask(target, { follow: true });
  },
  onBack: () => {
    const id = trail.pop();
    const previous = id && board.tasks.get(id);
    if (previous) showTask(previous);
    else artifactDialog.modal.close();
  },
});

/** The files chosen for a card that was just created go to it now, one request each: the card stays whatever fails, and the failures are said at the board. */
async function uploadDraftFiles(task, files) {
  const failed = await uploadAll(files, (file) => request(uploadUrl(task.id), { method: "POST", body: uploadBody(file.name, file.bytes) }));
  if (failed.length) board.showError(t("workbench.draft_upload_failed", { title: task.title, files: failed.map((file) => (file.reason ? `${file.name} (${file.reason})` : file.name)).join(", ") }));
}

/** The rails show the card that is being created: nothing chosen, its field values from the draft (they are collected, not saved), no pipeline suggested. */
function showNewCard() {
  const card = draftCard(artifactDialog.cardDraft);
  fieldRail.show(null); // drawn again from the draft, whatever the rail showed before
  neededRail.show(null);
  fieldRail.show(card);
  fieldRail.setLocked(false);
  neededRail.show(card);
  neededRail.setLocked(false);
  processing.showNew();
}

/** Ids of the artifacts left by following references, so "Back" can return to them. */
const trail = [];
async function showTask(task, { follow = false } = {}) {
  if (bodyOmitted(task)) {
    // the list holds the first words of a long text only: the dialog opens with the whole text (its size is fitted to it, Edit starts from it)
    try {
      task = await getTask(task.id);
    } catch (error) {
      board.showError(error.message);
      return;
    }
  }
  if (!canShowCard(task)) {
    board.showError(t("tasks.artifact_dialog.not_readable")); // no empty window for something that is no card
    return;
  }
  processing.show(task.id);
  if (follow && artifactDialog.editing) trail.push(artifactDialog.editing.id);
  else if (!follow && !artifactDialog.modal.isOpen) trail.length = 0;
  fieldRail.show(task); // before the dialog is sized: the rail's fields are part of the height it needs
  fieldRail.setLocked(board.locked.has(task.id));
  neededRail.show(task);
  neededRail.setLocked(board.locked.has(task.id));
  artifactDialog.openView(
    task,
    board.laneTitle(task.lane_id),
    board.laneHue(task.lane_id),
    board.parentLabel(task),
    trail.length > 0,
  );
  keepLabelChoice(task.id);
  artifactDialog.subtitle.disabled = board.locked.has(task.id);
  cardWatch.show(task);
  if (needsFullBody(task)) loadFullBody(task.id); // the list carries a preview only; the dialog reads the whole text
}

/** The open dialog gets the body with its references filled in (the board's list holds the first words only). */
async function loadFullBody(id) {
  try {
    const full = await getTask(id);
    if (artifactDialog.editing?.id === id) {
      artifactDialog.refreshView(full);
      keepLabelChoice(id);
    }
  } catch {
    // the dialog keeps the body as it was written; the next event or opening tries again
  }
}

/** The artifact fields (ADR-044): the rail of the dialog and the editor behind the board's menu. */
let artifactFields = [];
function showFields(read) {
  artifactFields = read.fields;
  fieldRail.setFields(read.fields);
  neededRail.setFields(read.fields);
  processing.refreshNeeds(); // a field was added or removed: what the pipeline needs may now exist, or no longer
}

const deleteDialog = new ConfirmDialog(new Modal(document.getElementById("delete-task-modal")));

/** Ask, then delete the artifact; one that is already gone (404) is the outcome the user wanted. */
function confirmDelete(task) {
  const children = board.childCount(task.id);
  deleteDialog.open({
    message: t("executions.page.delete_subject_cannot_be_undone"),
    subject: task.title,
    note: children === 0 ? "" : tn("tasks.main.sub_artifacts", children),
    onConfirm: async () => {
      try {
        await deleteTask(task.id);
      } catch (error) {
        if (error.status !== 404) throw error;
      }
      board.remove(task.id);
      board.announce(t("tasks.main.artifact_deleted", { title: task.title }));
    },
  });
}

new CardDragController({ board, onDrop: (task, placement) => moveTaskTo(task, placement) });

// Right-hand navigation of the task dialog (Lane, Parent, Delete): collapsed by default.
const cardNavRoot = document.getElementById("card-nav"); // not [data-card-nav]: the window that answers a question has a rail too
const cardNav = new CollapsibleNav(cardNavRoot, cardNavRoot.querySelector("[data-card-nav-toggle]"), KEYS.cardNav, {
  expand: t("create_task.expand_artifact_details"),
  collapse: t("tasks.main.collapse_artifact_details"),
}, () => artifactDialog.refit()); // expanded, the rail needs the height of its labels: the dialog refits
const fieldRail = new FieldRail({
  rail: cardNavRoot,
  nav: cardNav,
  save: (id, values) => (id === NEW_CARD ? Promise.resolve(artifactDialog.collectFields(values)) : updateTask(id, { fields: values })),
  onSaved: (task) => {
    if (task.id !== NEW_CARD) board.upsert(task); // the card that is being created is not on the board
    neededRail.show(task);
    processing.refreshNeeds(); // what the card has for the fields the pipeline needs changed: Start follows
  },
  onLayout: () => artifactDialog.refit(), // the dialog grows with its navigation, as it does with its text
});
// The same fields again, only those the selected pipeline needs, between Pipeline and Stage (ADR-116, addendum 3); drawn while it needs one.
const neededRail = new FieldRail({
  rail: cardNavRoot,
  nav: cardNav,
  group: "needed",
  save: (id, values) => (id === NEW_CARD ? Promise.resolve(artifactDialog.collectFields(values)) : updateTask(id, { fields: values })),
  onSaved: (task) => {
    if (task.id !== NEW_CARD) board.upsert(task);
    fieldRail.show(task);
    processing.refreshNeeds();
  },
  onLayout: () => artifactDialog.refit(),
});

// The board's menu next to "Add lane": the artifact fields every artifact has. The window is a hidable part of the page (openartifact.board.windows): without it there is no editor and no item.
const fieldsWindow = document.getElementById("fields-modal");
const fieldsEditor = fieldsWindow ? new FieldsEditor(new Modal(fieldsWindow), replaceFields, (saved) => showFields(saved)) : null;
const boardMenu = new ActionMenu();

// The archive (ADR-071): a view of its own that takes the place of the lanes; the board's menu shows and hides it.
const boardElement = board.element;
const addLaneButton = document.querySelector("[data-add-lane]");
const archive = new ArchiveView({
  root: document.querySelector("[data-archive-view]"),
  fields: () => artifactFields,
  parentTitle: (id) => board.tasks.get(id)?.title ?? null,
  onRestored: (task) => {
    board.upsert(task);
    board.announce(t("archive.restored", { title: task.title }));
  },
  onOpen: (task) => showArchived(task),
  onError: (message) => board.showError(message),
});

// All the children of a card (ADR-095 add.4): the expand control of its accordion, its "+N archived" row, or the link on its card in the classic
// view. A row of a card on the board opens that card; a row of an archived one shows the archive and opens it there, and the card's window has
// "Back to board" until it is closed.
const childrenOverlay = new ChildrenOverlay({
  modal: new Modal(document.getElementById("children-overlay-modal")),
  activeChildren: (parent) => board.childrenOf(parent.id),
  laneHue: (status) => board.laneHue(status),
  laneTitle: (status) => board.laneTitle(status),
  runNote: (task) => board.runNote(task),
  onRestored: (task) => {
    board.upsert(task);
    board.announce(t("archive.restored", { title: task.title }));
  },
  onError: (message) => board.showError(message),
  onPickActive: (task) => {
    childrenOverlay.close();
    showTask(task);
  },
  onPickArchived: (task) => {
    childrenOverlay.close();
    showArchive(true);
    showArchived(task);
    artifactDialog.setOrigin(t("archived_children.back_to_board"), () => {
      artifactDialog.modal.close();
      showArchive(false);
    });
  },
});

// The Workbench of the card in the window (card #241, ADR-123): the storage entry of the rail opens an explorer of the files its Workbench nodes kept; the user can upload
// text files there and remove the ones they uploaded (card #368, the dialog to rename and the question before a removal are the shared ones).
/** The question before an uploaded or persisted file is removed; the notice that a linked file is gone uses it too (a notice: only its OK). */
const workbenchConfirm = new ConfirmDialog(new Modal(document.getElementById("delete-upload-modal")));
// the Workbench windows are a chunk ("workbench"): it loads when one opens, or on intent at the rail's entry
const workbenchView = lazyWindow(
  "workbench",
  (module) =>
    new module.WorkbenchView({
      modal: new Modal(document.getElementById("workbench-modal")),
      rename: new FormDialog(new Modal(document.getElementById("rename-upload-modal"))),
      confirm: workbenchConfirm,
    }),
  ["handleEvent"],
);
const workbenchDraft = lazyWindow("workbench", (module) =>
  new module.WorkbenchDraftView({
    modal: new Modal(document.getElementById("workbench-draft-modal")),
    loadLimits: () => request("/api/settings/run-limits"),
    onChange: (files) => artifactDialog.setDraftFiles(files),
  }),
);
// Watching the card (ADR-149): the rail's entry and the small window of the types; the server tells what happens to a watched card
const watchModal = document.getElementById("watch-modal");
const cardWatch = new CardWatch({
  rail: cardNavRoot,
  modal: watchModal ? new Modal(watchModal) : null,
  current: () => artifactDialog.editing,
  announce: (message) => board.announce(message),
  fail: (message) => board.showError(message),
  onChange: (id, watching) => board.setWatched(id, watching), // the watch icon of the card on the board follows (ADR-149 addendum 1)
});
workbenchView.watch(cardNavRoot.querySelector('[data-card-action="workbench"]'));
cardNavRoot.querySelector('[data-card-action="workbench"]').addEventListener("click", () => {
  const task = artifactDialog.editing;
  if (task) workbenchView.open(task);
  else workbenchDraft.open(artifactDialog.cardDraft.files); // the card does not exist yet: the files are only chosen, and go to it once it is created
});

// ── a link to a file of a card's Workbench (card #578, ADR-123 and ADR-077 addenda) ──────────────────────────────────────

/** The notice that a linked file is gone: a notice, not an error, with the reason as far as it is known; OK closes it and everything stays as it was. */
function showFileGone(reason) {
  workbenchConfirm.open({
    title: t("workbench.gone_title"),
    message: reason === "card" ? t("workbench.gone_card") : t("workbench.gone_file"),
    onConfirm: async () => {},
    blocked: true,
    closeLabel: t("common.ok"),
  });
}

/**
 * The card and the file a link names, read from the server: `{task}` when both are there, `{gone: "card"|"file"}` when one is not (a 404, with the
 * code the Workbench routes give), or null when the request failed otherwise (said at the board). The file is checked in the list of the card's
 * Workbench by its id: a file that is gone is never replaced by another one of the same name.
 */
async function linkedFile({ card, file }) {
  if (!isWorkbenchRef(card, file)) return { gone: "file" }; // an address with no file of this shape in it (typed by hand)
  let task;
  try {
    task = await getTask(card); // a number or an id; an archived card too
  } catch (error) {
    if (error.status === 404) return { gone: "card" };
    board.showError(error.message);
    return null;
  }
  try {
    const listed = await request(workbenchUrl(task.id));
    return findFile(listed, file) ? { task } : { gone: "file" };
  } catch (error) {
    if (error.status === 404) return { gone: error.code === "card_gone" ? "card" : "file" };
    board.showError(error.message);
    return null;
  }
}

/** A link in a text was clicked: the Workbench of its card opens on the file over whatever is open (the window of a card stays below it), or the notice says that it is gone. */
async function openWorkbenchLink(target) {
  const found = await linkedFile(target);
  if (found?.gone) showFileGone(found.gone);
  else if (found) await workbenchView.open(found.task, { file: target.file });
}

/** The address of a file (`/artifacts/<number>/workbench/<id>`, sent here as `/?artifact=<number>&workbench=<id>`): the card opens as from the board (an
 * archived one read only), then its Workbench on the file; a card or file that is gone leaves the board with the notice. */
async function openWorkbenchAddress(target) {
  const found = await linkedFile(target);
  if (!found) return;
  if (found.gone) {
    showFileGone(found.gone);
    return;
  }
  const { task } = found;
  if (task.archived_at) await showArchived(task);
  else await showTask(board.tasks.get(task.id) ?? task);
  if (artifactDialog.editing?.id === task.id) await workbenchView.open(task, { file: target.file });
}

followWorkbenchLinks((target) => openWorkbenchLink(target)); // every text drawn as Markdown on this page: a card's text, a comment, the archive, the assistant

/** An archived card in the same window as a card of the board, read only; its rail offers "Remove from archive" (ADR-071). */
async function showArchived(task) {
  if (!canShowCard(task, { archived: true })) {
    board.showError(t("tasks.artifact_dialog.not_readable"));
    return;
  }
  processing.show(task.id);
  trail.length = 0;
  artifactDialog.openView(task, task.archived_from_lane ?? "–", board.laneHue(task.archived_from_lane_id), board.parentLabel(task), false, { readOnly: true });
  fieldRail.show(task);
  fieldRail.setLocked(true);
  neededRail.show(task);
  neededRail.setLocked(true);
}
/** Reorder the lanes (ADR-092): the board's menu switches it; a failed save draws the lanes the server has. */
const laneReorder = new LaneReorder({
  board,
  save: reorderLanes,
  onLanes: async (lanes) => showLanes(lanes ?? (await listLanes())),
});
/** Show or hide the archive in place of the lanes; `history: false` when the address already says it (Back, Forward, a reload, ADR-180). */
function showArchive(on, { history = true } = {}) {
  if (on) laneReorder.set(false);
  boardElement.hidden = on;
  search.setVisible(!on);
  if (addLaneButton) addLaneButton.hidden = on;
  archive.show(on, { history });
}
// the archive is part of the address (`?view=archive` and its filters): Back and Forward show or hide it, a reload or a link opens it
window.addEventListener("popstate", () => {
  const wanted = ArchiveView.wanted();
  if (wanted !== archive.visible) showArchive(wanted, { history: false });
});
if (ArchiveView.wanted()) showArchive(true, { history: false });
/** The plan of the slot openartifact.board.menu (set once, below): null until then, which is every built-in item. */
let menuPlan = null;
document.querySelector("[data-board-menu]")?.addEventListener("click", (event) => {
  const own = {
    fields: () => fieldsEditor && { label: t("index.artifact_fields"), icon: "tag", onSelect: () => fieldsEditor.open(artifactFields) },
    "reorder-lanes": () => ({ label: laneReorder.on ? t("index.stop_reorder_lanes") : t("index.reorder_lanes"), icon: "grip", onSelect: () => laneReorder.set(!laneReorder.on) }),
    archive: () => ({ label: archive.visible ? t("index.hide_archive") : t("index.show_archive"), icon: "inbox", onSelect: () => showArchive(!archive.visible) }),
    settings: () => ({ label: t("common.settings"), icon: "settings", onSelect: () => laneControls.settings.open({ kind: "board" }, board.laneChoices()) }),
  };
  boardMenu.toggle(event.currentTarget, menuItems(MENU_SLOT, menuPlan, own), t("tasks.main.board"));
});

/** The slots of the board (ADR-131, addendum 27), each planned ONCE: a foreign module is imported here, not per card; the board and the lane menus
 * then call plain functions. The page loads its cards after the plans are made. A plan that cannot be made leaves the built-in parts. */
const boardApi = { board, t, request };
const slotPlans = Promise.all([
  planParts(TOOLBAR_SLOT, BUILTIN_TOOLBAR, { ...boardApi, toolbar: document.querySelector(".action-row") }),
  planParts(MENU_SLOT, BUILTIN_MENU, boardApi),
  planParts(CARD_PARTS_SLOT, BUILTIN_CARD_PARTS, boardApi),
  planParts(CARD_ACTIONS_SLOT, BUILTIN_CARD_ACTIONS, boardApi),
  planParts(LANE_TOOLS_SLOT, BUILTIN_LANE_TOOLS, boardApi),
])
  .then(([, menu, cardParts, cardActions, laneTools]) => {
    menuPlan = menu;
    laneControls.setTools(laneTools);
    board.setParts({ cardParts, cardActions });
  })
  .catch((problem) => console.error("openartifact.board: the slots could not be planned, the built-in parts stay", problem));

/** The slots of the artifact dialog (ADR-131, addendum 29), planned once like the board's: the dialog calls the foreign parts when it shows a card. */
if (fieldsEditor) {
  planFieldTypes({ t, request })
    .then((types) => {
      fieldsEditor.extraTypes = types;
    })
    .catch((problem) => console.error("openartifact.artifact-fields: the field types could not be planned, the built-in types stay", problem));
}
planDialog({ dialog: artifactDialog, t, request })
  .then((plans) => artifactDialog.setParts(plans))
  .catch((problem) => console.error("openartifact.artifact-dialog: the slots could not be planned, the built-in parts stay", problem));

// Lane switch inside the task dialog. Two entry points: the lane chip under the title (a
// deliberately unadorned "hidden" feature) and the Lane field of the rail. The lane list comes
// from the board, so it follows whatever lanes the page renders.
const lanePicker = new LanePicker({
  container: document.getElementById("create-task-modal"),
  inline: document.querySelector("[data-lane-chips]"),
});
// Pipeline / Stage / Action and Start / Stop in the rail; runs lock the artifact while they run.
const processing = new ProcessingPanel({
  rail: cardNavRoot,
  button: document.querySelector('[data-card-action="run"]'),
  picker: lanePicker,
  onLock: (taskId, locked) => {
    board.setLocked(taskId, locked);
    if (artifactDialog.editing?.id === taskId && !artifactDialog.readOnly) {
      artifactDialog.subtitle.disabled = locked;
      fieldRail.setLocked(locked);
      neededRail.setLocked(locked);
    }
  },
  onError: (message) => board.showError(message),
  onNeeds: (needs) => neededRail.setNeeds(needs),
  onTarget: (owner, target) => {
    if (owner === NEW_CARD) artifactDialog.setDraftTarget(target); // the card that is being created: sent with the create request, nothing is started
  },
});
processing.onRun = (taskId, run) => board.setRun(taskId, run);

function pickLane(trigger, placement, variant = "list") {
  lanePicker.toggle({
    trigger,
    placement,
    variant,
    label: t("modal.move_to_lane"),
    current: artifactDialog.currentStatus(),
    lanes: board.statuses.map((status) => ({
      id: status,
      title: board.laneTitle(status),
      hue: board.laneHue(status),
    })),
    onSelect: async (status) => {
      const editing = artifactDialog.editing;
      const previous = artifactDialog.currentStatus();
      artifactDialog.setLane(status, board.laneTitle(status), board.laneHue(status));
      if (!editing) return; // new task: only the target lane changes
      const task = board.tasks.get(editing.id) ?? editing;
      const moved = await moveTaskTo(task, { status });
      if (!moved && artifactDialog.editing?.id === editing.id) {
        artifactDialog.setLane(previous, board.laneTitle(previous), board.laneHue(previous));
      }
    },
  });
}
// "#" in the body offers the artifacts of the board (not the one being edited).
new ReferencePicker({
  textarea: artifactDialog.bodyInput,
  container: document.getElementById("create-task-modal"),
  getItems: () =>
    board
      .inBoardOrder()
      .filter((t) => t.id !== artifactDialog.editing?.id)
      .map((t) => ({ number: t.number, title: t.title, hue: board.laneHue(t.lane_id) })),
});

// Parent: any other artifact except the task itself and everything below it (no cycles).
async function setParent(id, parentId) {
  const task = board.tasks.get(id);
  if (!task || board.locked.has(id) || (task.parent_id ?? null) === parentId) return;
  const previous = task;
  board.upsert({ ...task, parent_id: parentId });
  artifactDialog.setParent(board.parentLabel(board.tasks.get(id)));
  try {
    board.upsert(await updateTask(id, { parent_id: parentId }));
    for (const parent of parentsToRefresh(previous.parent_id, parentId)) refreshParent(parent); // the parent it left reads its progress again, too
  } catch (error) {
    if (error.status === 404) {
      board.remove(id);
    } else {
      board.upsert(previous);
      artifactDialog.setParent(board.parentLabel(previous));
      board.showError(t("tasks.main.parent_change_failed", { title: task.title, why: error.status === 422 ? t("tasks.main.would_create_loop") : t("tasks.main.please_try_again") }));
    }
  }
}
cardNavRoot.querySelector('[data-card-field="parent"]').addEventListener("click", (event) => {
  const editing = artifactDialog.editing;
  if (!editing) {
    // a card that is being created: the same list as for a saved card (it has no descendants yet), the choice is only remembered for the create request
    lanePicker.toggle({
      trigger: event.currentTarget,
      items: parentChoicesFor({ cards: board.inBoardOrder(), draft: artifactDialog.cardDraft, noParentLabel: t("tasks.main.no_parent"), hueOf: (card) => board.laneHue(card.lane_id) }),
      caption: t("tasks.main.parent"),
      placement: "left",
      search: parentSearch(t("tasks.main.parent_search"), t("tasks.main.parent_search_empty")),
      onSelect: (value) => {
        artifactDialog.setDraftParent(value || null);
        artifactDialog.setParent(parentTitleOf(board.inBoardOrder(), artifactDialog.cardDraft));
      },
    });
    return;
  }
  const task = board.tasks.get(editing.id);
  if (!task || board.locked.has(task.id)) return;
  const blocked = board.descendantIds(task.id);
  const items = parentChoices({
    cards: board.inBoardOrder(),
    selfId: task.id,
    blocked,
    currentParentId: task.parent_id,
    noParentLabel: t("tasks.main.no_parent"),
    hueOf: (card) => board.laneHue(card.lane_id),
  });
  lanePicker.toggle({
    trigger: event.currentTarget,
    items,
    caption: t("tasks.main.parent"),
    placement: "left",
    search: parentSearch(t("tasks.main.parent_search"), t("tasks.main.parent_search_empty")), // the matching of the board search (ADR-091)
    onSelect: (value) => setParent(task.id, value || null),
  });
});
artifactDialog.subtitle.addEventListener("click", (event) => {
  if (!board.locked.has(artifactDialog.editing?.id)) pickLane(event.currentTarget, "below", "chips");
});
const labelTurns = new Map(); // card id -> the number of the newest label save
const labelQueue = new Map(); // card id -> the label save in flight (or done)
const pendingLabels = new Map(); // card id -> the set its newest label save sends, until that save is answered

/** While a label save of the card is on its way, the open dialog shows that save's choice: a state of the card read meanwhile (its event, its whole
 * text, the dialog opened again) may hold the labels of an earlier save, and the next click in the picker starts from what the dialog shows. */
function keepLabelChoice(id) {
  const chosen = pendingLabels.get(id);
  if (chosen && artifactDialog.editing?.id === id) artifactDialog.setLabelIds(chosen);
}

/** Give the card in the dialog another set of labels (ADR-098): optimistic like the state, put back when the server refuses; a card that is being
 * created only remembers the choice. A save sends the card's whole set, so the saves of one card are sent one after the other and only the newest
 * answer is shown: sent at once, the later answer could undo the other, and the server refused the later one when both added the same label (CI run
 * 47314314748). */
async function setCardLabels(ids) {
  const editing = artifactDialog.editing;
  if (!editing) {
    artifactDialog.setLabelIds(ids);
    return labelPicker.update(pickerItems(board.labels, ids));
  }
  artifactDialog.setLabelIds(ids);
  labelPicker.update(pickerItems(board.labels, ids));
  const turn = (labelTurns.get(editing.id) ?? 0) + 1;
  labelTurns.set(editing.id, turn);
  pendingLabels.set(editing.id, ids);
  const queued = (labelQueue.get(editing.id) ?? Promise.resolve()).then(() => sendCardLabels(board.tasks.get(editing.id) ?? editing, ids, turn));
  labelQueue.set(editing.id, queued);
  return queued;
}

/** One label save of a card. Its answer goes into the dialog only if no later choice is queued (until that one's answer the dialog shows that
 * choice) and only while the dialog still shows this card. */
async function sendCardLabels(task, ids, turn) {
  const newest = () => labelTurns.get(task.id) === turn;
  const open = () => artifactDialog.editing?.id === task.id;
  const previous = carriedIds(task);
  try {
    const saved = await updateTask(task.id, { labels: ids });
    board.upsert(saved);
    if (newest() && open()) artifactDialog.setLabelIds(carriedIds(saved));
  } catch (error) {
    if (error.status === 404) return board.remove(task.id);
    if (!newest()) return; // the later save sends the whole set again
    if (open()) {
      artifactDialog.setLabelIds(previous);
      labelPicker.update(pickerItems(board.labels, previous));
    }
    board.showError(t("tasks.main.labels_change_failed", { title: task.title }));
  } finally {
    if (newest()) pendingLabels.delete(task.id); // answered: from now on the dialog shows what the server says
  }
}
cardNavRoot.querySelector('[data-card-field="labels"]').addEventListener("click", (event) => {
  labelPicker.toggle({
    trigger: event.currentTarget,
    items: pickerItems(board.labels, artifactDialog.currentLabelIds()),
    caption: t("nav.labels.label"),
    onToggle: (id) => setCardLabels(toggled(artifactDialog.currentLabelIds(), id)),
  });
});
/** Give the card in the dialog another state (ADR-097): optimistic like the parent, put back when the server refuses; a card that is being
 * created only remembers the choice. */
async function setCardState(stateId) {
  const editing = artifactDialog.editing;
  if (!editing) return artifactDialog.setState(stateId);
  const task = board.tasks.get(editing.id) ?? editing;
  if (task.state_id === stateId) return;
  const previous = task.state_id;
  artifactDialog.setState(stateId);
  board.upsert({ ...task, state_id: stateId });
  try {
    board.upsert(await updateTask(task.id, { state: stateId }));
  } catch (error) {
    if (error.status === 404) return board.remove(task.id);
    board.upsert({ ...task, state_id: previous });
    artifactDialog.setState(previous);
    board.showError(t("tasks.main.state_change_failed", { title: task.title }));
  }
}
cardNavRoot.querySelector('[data-card-field="state"]').addEventListener("click", (event) => {
  lanePicker.toggle({
    trigger: event.currentTarget,
    items: stateChoices(board.states, artifactDialog.currentStateId()),
    caption: board.states?.title || t("nav.state.label"),
    placement: "left",
    onSelect: (value) => setCardState(value),
  });
});
cardNavRoot.querySelector('[data-card-field="lane"]').addEventListener("click", (event) => {
  if (!board.locked.has(artifactDialog.editing?.id)) pickLane(event.currentTarget, "left");
});
cardNavRoot.querySelector('[data-card-action="archive"]').addEventListener("click", async () => {
  const task = artifactDialog.editing;
  if (!task || artifactDialog.busy || board.locked.has(task.id)) return;
  try {
    await archiveTask(task.id);
    artifactDialog.modal.close();
    board.remove(task.id);
    board.announce(t("tasks.main.archived_title", { title: task.title }));
    if (archive.visible) archive.load();
  } catch (error) {
    if (error.status === 404) board.remove(task.id);
    else board.showError(t("tasks.main.archive_failed", { title: task.title }));
  }
});
/** Pin a card (it joins the end of the pinned block of its lane) or unpin it (it goes to the top of the unpinned part), ADR-108. */
async function setPinned(task, pinned) {
  const current = board.tasks.get(task.id) ?? task;
  if (Boolean(current.pinned) === pinned) return;
  try {
    const saved = await updateTask(current.id, { pinned });
    board.upsert(saved);
    if (artifactDialog.editing?.id === saved.id) artifactDialog.setPinned(saved.pinned);
    board.announce(pinned ? t("tasks.main.pinned_title", { title: current.title }) : t("tasks.main.unpinned_title", { title: current.title }));
  } catch (error) {
    if (error.status === 404) board.remove(current.id);
    else board.showError(t("tasks.main.pin_failed", { title: current.title }));
  }
}
cardNavRoot.querySelector('[data-card-action="pin"]').addEventListener("click", () => {
  const task = artifactDialog.editing;
  if (!task && !artifactDialog.busy) return artifactDialog.setPinned(!artifactDialog.cardDraft.pinned); // a card that is being created: pinned with the create request
  if (!task || artifactDialog.readOnly || artifactDialog.busy) return;
  setPinned(task, !(board.tasks.get(task.id) ?? task).pinned);
});
cardNavRoot.querySelector('[data-card-action="unarchive"]').addEventListener("click", async () => {
  const task = artifactDialog.editing;
  if (!task || !artifactDialog.readOnly || artifactDialog.busy) return;
  if (await archive.restore(task)) artifactDialog.modal.close();
});
cardNavRoot.querySelector('[data-card-action="delete"]').addEventListener("click", () => {
  const task = artifactDialog.editing;
  if (!task || artifactDialog.busy || board.locked.has(task.id)) return;
  artifactDialog.modal.close(); // hand over from the editor to the delete confirmation
  confirmDelete(task);
});

// ── DOM events ────────────────────────────────────────────────────────

board.element.addEventListener("click", (event) => {
  const button = event.target.closest("[data-create-task]");
  if (!button) return;
  artifactDialog.openCreate(button.dataset.laneId, button.dataset.laneTitle, board.laneHue(button.dataset.laneId));
  showNewCard();
});

board.element.addEventListener("click", (event) => {
  const card = event.target.closest(".task-card");
  const task = board.taskOf(card);
  if (!task) return;
  if (event.target.closest("[data-pin-task]")) setPinned(task, false); // the small pin of a pinned card unpins it
  else if (event.target.closest("[data-watch-task]")) openWatch(task, event.target.closest("[data-watch-task]")); // the watch icon: its popover, not the card
  else if (event.target.closest("[data-done-task]")) markDone(task, event.target.closest("[data-done-task]")); // the check mark of a parent whose children are all done (ADR-109)
  else if (event.target.closest("[data-delete-task]")) {
    if (!board.locked.has(task.id)) confirmDelete(task);
  }
  else showTask(task); // click anywhere else on the card opens it
});

/** The popover of the watch icon on a card (ADR-149 addendum 1): the types of the card dialog's watch window, Save and Stop watching. */
const watchPopover = new WatchPopover();

/** The watch icon of a card was clicked: ask the server for the watch (the board knows only whether there is one) and open the popover next to the
 * icon. The answer of the server is what the icon shows from then on: a card that is not watched any more loses its icon and opens nothing. */
async function openWatch(task, trigger) {
  if (watchPopover.isOpen && watchPopover.trigger === trigger) return watchPopover.close();
  let watch;
  try {
    watch = await getWatch(task.id);
  } catch (error) {
    if (error.status === 404) board.remove(task.id);
    else board.showError(error.detail ?? (error.message || t("watch.failed")));
    return;
  }
  board.setWatched(task.id, watch.watching);
  if (!watch.watching || !trigger.isConnected || trigger.hidden) return;
  watchPopover.toggle(trigger, {
    number: task.number,
    watch,
    back: board.cards.get(task.id) ?? null,
    onSave: async (types) => {
      await putWatch(task.id, types);
      board.setWatched(task.id, true);
      board.announce(t("watch.saved", { number: task.number }));
    },
    onStop: async () => {
      await deleteWatch(task.id);
      board.setWatched(task.id, false); // the icon goes at once
      board.announce(t("watch.stopped", { number: task.number }));
    },
  });
}

/** The menu of the check mark when the board has several done lanes: which one the parent goes to. */
const doneMenu = new ActionMenu();

/** The check mark of a parent whose children are all done (ADR-109): one click moves it into the done lane (a small menu to choose when there are several).
 * Nothing makes a parent done by itself; this is the user's click, and it is a move like any other (the rules of the lane apply). */
function markDone(task, trigger) {
  const check = closeCheck(task, board.laneMeanings(), { locked: board.locked.has(task.id) });
  if (!check.visible || check.blocked) return;
  const go = (status) => moveTaskTo(task, { status });
  if (check.targets.length === 1) go(check.targets[0].id);
  else doneMenu.toggle(trigger, check.targets.map((lane) => ({ label: lane.title, onSelect: () => go(lane.id) })), t("tasks.board.mark_done_menu"));
}

/** The progress of a parent follows its children: a child that arrived, moved or went is a reason to read its parent again (ADR-109). */
function refreshParent(id) {
  if (!id || !board.known(id)) return; // the parent's own task.created may still wait for its frame
  getTask(id).then((task) => board.upsert(task)).catch(() => {});
}

/** Keyboard reorder inside the lane: -1 = one place up, +1 = one place down. A card the board search hides is not a place: the card passes the next
 * VISIBLE one, and its position is taken between the neighbours in the whole lane so the order stays right for the hidden ones. */
function reorder(task, direction) {
  const card = board.cards.get(task.id);
  const siblings = [...card.parentElement.children];
  const i = siblings.indexOf(card);
  const taskAt = (n) => board.taskOf(siblings[n]);
  const visible = (n) => siblings[n] && !siblings[n].hidden;
  const sameBlock = (n) => Boolean(taskAt(n)?.pinned) === Boolean(task.pinned); // a card does not leave its block (pinned / unpinned, ADR-108)
  if (direction < 0) {
    let up = i - 1;
    while (up >= 0 && !visible(up)) up -= 1;
    if (up < 0 || !sameBlock(up)) return Promise.resolve(true);
    return moveTaskTo(task, { beforeId: siblings[up].dataset.taskId, position: pinBetween(taskAt(up - 1), taskAt(up), task.pinned) });
  }
  let down = i + 1;
  while (down < siblings.length && !visible(down)) down += 1;
  if (down >= siblings.length || !sameBlock(down)) return Promise.resolve(true);
  return moveTaskTo(task, {
    beforeId: siblings[down + 1]?.dataset.taskId ?? null,
    position: pinBetween(taskAt(down), taskAt(down + 1), task.pinned),
  });
}

// Keyboard: Enter opens the focused card, Alt+←/→ moves it to another lane, Alt+↑/↓ reorders it
// inside its lane, Delete removes it.
board.element.addEventListener("keydown", (event) => {
  const icon = event.target.closest("[data-lane-strip] [data-task-id]"); // the number icon of a collapsed lane: only the moves, Enter is its button's click
  const card = icon ? board.cards.get(icon.dataset.taskId) : event.target.closest(".task-card");
  if (!card || (!icon && event.target !== card) || (icon && !(event.altKey && event.key.startsWith("Arrow")))) return;
  const task = board.taskOf(card);
  if (!task) return;
  const focusAgain = () => (icon ? board.stripIcon(task.id) : card)?.focus();

  if (board.locked.has(task.id) && event.key !== "Enter" && event.key !== " ") return; // being processed
  if (board.reordering && event.altKey) return; // the lanes are being reordered: a card is not moved (ADR-092)
  if (event.key === "Delete") {
    event.preventDefault();
    if (board.deleteShown) confirmDelete(task); // the bin is a part the layout may hide: its key goes with it
  } else if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    showTask(task);
  } else if (event.altKey && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
    event.preventDefault();
    const index = board.statuses.indexOf(task.lane_id) + (event.key === "ArrowLeft" ? -1 : 1);
    const status = board.statuses[index];
    if (status) moveTaskTo(task, { status }).then(focusAgain);
  } else if (event.altKey && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
    event.preventDefault();
    reorder(task, event.key === "ArrowUp" ? -1 : 1).then(focusAgain);
  }
});

// ── Live updates ──────────────────────────────────────────────────────

const BOARD_URLS = { states: "/api/board/states", labels: "/api/board/labels", sort: "/api/board/sort" };
let pendingStart = null; // the requests of the page's start, until the stream has opened once (set below, after the stream is connected)
connectEvents({
  onClosed: () => {
    // The stream is refused for good, e.g. the sign-in expired: any request then goes to the sign-in page.
    listTasks().catch(() => {});
    board.showError(t("execution.flow_page.live_updates_stopped_reload_page"), { sticky: true });
  },
  onOpen: () => {
    // The first connect: the start of the page has asked for the cards, states, labels and sort rules a moment ago (the stream is opened before it asks),
    // so they are not asked again; only what the start could not read is. Every reconnect: resync, events of the gap are not replayed.
    const first = pendingStart;
    pendingStart = null;
    const reloads = {
      cards: () => board.load(),
      states: () => listStates().then(unlessUnchanged(BOARD_URLS.states, showStates)).catch(() => {}),
      labels: () => listLabels().then(unlessUnchanged(BOARD_URLS.labels, showLabelList)).catch(() => {}),
      sort: () => listSort().then(unlessUnchanged(BOARD_URLS.sort, (sort) => board.setSort(sort))).catch(() => {}),
    };
    // What the first HTML carried (`older`) is older than the stream: it is read again, but after the start has shown it (an answer that comes first would be
    // overwritten by the older one). The lanes, the lane headers and the artifact fields are read at every open, as before. The lanes are read at once, as
    // before the first HTML carried them (a rename that came while the cards load shows without them): what the page drew from a read, an event or its own
    // change is newer than the HTML, which is then not shown over it (`lanesDrawn`).
    const resync = () => {
      listLaneHeader().then(unlessUnchanged("/api/board/lane-header", showLaneHeader)).catch(() => {});
      listFields().then(unlessUnchanged("/api/artifact-fields", showFields)).catch(() => {});
    };
    readLanes().catch(() => {});
    if (first) {
      const older = ["states", "labels", "sort"].filter((name) => answeredFromDocument.has(BOARD_URLS[name]));
      recoverAtOpen(first, reloads, older, first.done);
      first.done.then(resync, resync);
    } else {
      Object.values(reloads).forEach((reload) => reload());
      resync();
    }
    // always read at the open, the first one too: a run that began between the early read of the start and the stream's opening is only here
    processing.readRuns(listRuns).catch(() => {}); // a run an event told since is newer than the answer (tasks/runs-read-model.js)
    history.load(); // missed events are not replayed
    comments.load();
  },
  onEvent: (type, data) => {
    archive.handleEvent(type);
    childrenOverlay.handleEvent(type);
    workbenchView.handleEvent(type, data);
    if ((type === "task.updated" || type === "task.moved" || type === "task.created") && data.archived_at) {
      board.queueRemove(data.id); // an archived card is not on the board
      if (artifactDialog.editing?.id === data.id && !artifactDialog.readOnly) artifactDialog.modal.close(); // the read-only window is where an archived card is looked at
    } else if (type === "run.updated") {
      processing.upsert(data);
    }
    else if (type.startsWith("execution.") || type === "activity.created") history.handleEvent(type, data);
    else if (type.startsWith("comment.")) {
      comments.handleEvent(type, data);
      if (type === "comment.deleted") history.handleEvent(type, data); // its entry in the timeline becomes "deleted a comment"
    } else if (type === "task.deleted") {
      if (artifactDialog.readOnly && artifactDialog.editing?.id === data.id) artifactDialog.modal.close();
      const known = board.known(data.id); // its task.created may still wait for its frame
      if (!known) board.queueLoad(); // an archived card is gone: the count of archived cards of its parent changes
      const parent = known?.parent_id;
      board.queueRemove(data.id);
      refreshParent(parent);
      processing.remove(data.id);
    }
    else if (type === "board.lanes") showLanesEvent(data.lanes);
    else if (type === "task.questions") board.setOpenQuestions(data.task_id, data.open_questions); // the "waiting for you" chip follows (ADR-103)
    else if (type === "board.states") showStates(data);
    else if (type === "board.labels") showLabelList(data);
    else if (type === "board.lane_header") showLaneHeader(data);
    else if (type === "board.sort") {
      board.setSort(data);
      rulesDialog.sortChanged(data); // the open settings (the board's or a lane's) show the same rules
    } // the lanes order their cards by the new rules at once (ADR-107)
    else if (type === "artifact_fields.changed") {
      showFields(data);
      board.queueLoad(); // the first words of a card come from its fields
      const open = artifactDialog.editing;
      if (open && artifactDialog.mode === "view") loadFullBody(open.id); // a referenced field changed
    }
    else if (type === "board.resync") board.queueLoad(); // positions changed, or the rules: marks, archived and deleted cards (board.updated and cards.rules.changed are always followed by it: one load)
    else if (type === "settings.changed") {
      if (data.personal) {
        board.setView(data.personal.board_view); // classic or grouped: the cards are drawn again, nothing is reloaded for it
        board.setGroupsDefault(data.personal.board_groups_open); // a change forgets the accordions opened or closed by hand
        board.setProgressMode(data.personal.board_progress); // the progress row of the parents follows at once, in this window and the others
        board.queueLoad(); // marked or not: the server sends the cards the other way now
        const open = artifactDialog.editing;
        if (open && artifactDialog.mode === "view") loadFullBody(open.id);
      }
    }
    else if (type === "notification.sent") {
      // no card: the notifications of the shell show it (components/notifications.js)
    } else if (type === "task.created" || type === "task.updated" || type === "task.moved") { // the other kinds of event carry no card
      if (artifactDialog.readOnly && artifactDialog.editing?.id === data.id) artifactDialog.modal.close(); // it left the archive (here or elsewhere)
      const formerParent = board.known(data.id)?.parent_id; // read before the card is replaced: the parent it may have left
      board.queueUpsert(data); // task.created / task.updated / task.moved: drawn with the other events of the frame
      for (const parent of parentsToRefresh(formerParent, data.parent_id)) refreshParent(parent);
      artifactDialog.refreshView(data);
      keepLabelChoice(data.id);
      if (artifactDialog.mode === "view" && artifactDialog.editing?.id === data.id) {
        fieldRail.show(data);
        neededRail.show(data);
        processing.refreshNeeds(); // changed here or in another window
      }
    }
  },
});

// `/?artifact=12` opens that artifact once the board has loaded (the global execution list links here).
registerScreenReader(() => artifactDialog.screen()); // the open card, for the assistant when it asks what is on the screen (card #289)

const wanted = new URLSearchParams(window.location.search).get("artifact");
/** `&tab=history` opens the card on its History tab (the link of a notification of a watched card, ADR-149). */
const wantedTab = new URLSearchParams(window.location.search).get("tab");
/** `&workbench=<file id>` opens the card's Workbench on that file (the address of a file, card #578). */
const wantedFile = new URLSearchParams(window.location.search).get("workbench");
/** The board view of the personal settings (ADR-095); a failing read leaves the classic view (`startBoard` leaves a failed request out). */
function applyBoardView(personal) {
  board.setGroupsDefault(personal.board_groups_open, { first: true });
  board.setProgressMode(personal.board_progress);
  board.setView(personal.board_view);
}
board.onOpenRow = (task) => showTask(task); // a row of an accordion opens its card like the card itself
board.onOpenChildren = (task, options) => childrenOverlay.open(task, options); // the expand control, "+N archived" or the link of a card

// The start: every request goes out now, the stream is already connected above; the cards are drawn once the slots are planned and the view, states, labels and sort rules are applied.
/** The early read of the runs: its token is taken when it is asked, the cards are drawn before its answer is shown. */
function askRuns() {
  const token = processing.beginRead();
  return listRuns().then((runs) => ({ runs, token }), (error) => {
    processing.endRead();
    throw error;
  });
}
pendingStart = startBoard({
  requests: { view: getPersonalSettings, states: listStates, labels: listLabels, sort: listSort, cards: listBoardTasks, runs: askRuns },
  apply: {
    view: applyBoardView,
    states: showStates,
    labels: showLabelList,
    sort: (sort) => board.setSort(sort),
    runs: ({ runs, token }) => {
      processing.setRuns(runs, token); // what changed since it was asked is not replaced (tasks/runs-read-model.js)
      processing.endRead();
    },
  },
  planned: slotPlans,
  draw: (cards) => board.load(cards),
});
// The lanes, the lane headers and the artifact fields the first HTML carries are taken now, before the stream's open asks for them (its read is the resync:
// the HTML is older than the stream) and shown when the cards are drawn.
const inHtml = { lanes: firstDataOf("/api/lanes"), header: firstDataOf("/api/board/lane-header"), fields: firstDataOf("/api/artifact-fields") };
pendingStart.done.then(() => {
  if (inHtml.lanes !== undefined && !lanesDrawn) showLanes(inHtml.lanes);
  if (inHtml.header !== undefined) showLaneHeader(inHtml.header);
  if (inHtml.fields !== undefined) showFields(inHtml.fields);
  if (wantedFile !== null) {
    openWorkbenchAddress({ card: (wanted ?? "").replace(/^#/, ""), file: wantedFile });
    return;
  }
  // do not depend on the event stream for the first paint
  const task = wanted && [...board.tasks.values()].find((t) => String(t.number) === wanted.replace(/^#/, ""));
  if (!task) return;
  showTask(task).then(() => {
    if (wantedTab === "history") artifactDialog.openTab("history");
  });
});
