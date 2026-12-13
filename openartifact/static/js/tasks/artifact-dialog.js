/* The artifact dialog: a FormDialog (title, body) in three modes: "create" (form), "view"
 * (read-only, references are links) and "edit" (form). An existing artifact opens in view mode;
 * saving an edit returns to it. Adds to the base only what is artifact-specific: the view, the
 * number, the lane chip, the rail's parent/lane fields and the draft. Where a saved artifact
 * goes is delegated via createTask/updateTask/onSaved, so this module never touches the board. */
import { attachCopy } from "../components/copy-button.js";
import { FormDialog } from "../components/form-dialog.js";
import { Tabs } from "../components/tabs.js";
import { headerTools } from "../components/header-tools.js";
import { applyColour, applyFormat, applyTone, drawLabels } from "./card-marks.js";
import { ResolvedLegend } from "../components/resolved-legend.js";
import { bodyOmitted, bodySegments, bodyText, rememberWarnings, warningsFor } from "./body-model.js";
import { canShowCard } from "./card-showable-model.js";
import { MarkdownBar } from "../components/markdown-bar.js";
import { renderBody, renderReferences } from "./references.js";
import { pinView } from "./pin-model.js";
import { waitingLabels } from "./wait-model.js";
import { createPayload, draftCard, emptyDraft, withFields, withFiles, withParent, withPinned, withTarget } from "./create-draft-model.js";
import { DIALOG_SECTIONS_SLOT, DIALOG_TABS_SLOT, showParts } from "./dialog-parts.js";
import { t } from "../i18n.js";

/** Share of the viewport height a saved artifact's dialog may use at most. */
const AVAILABLE_HEIGHT = 0.9;
const FIT_SLACK = 10;
/** A saved artifact's dialog is never smaller than this (px): the History tab needs room for its list. */
const MIN_FIT_HEIGHT = 560;

/** What the label of a card that waits for its children says: how far the children are, and that a wake is kept for the card. */
function waitingText({ done, total, remembered }) {
  return remembered ? t("tasks.board.waiting_for_children_woken", { done, total }) : t("tasks.board.waiting_for_children_title", { done, total });
}

export class ArtifactDialog extends FormDialog {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal
   * @param {(task: {title: string, body: string, status: string}) => Promise<object>} options.createTask
   * @param {(id: string, fields: {title: string, body: string|null}) => Promise<object>} options.updateTask
   * @param {(task: object) => void} options.onSaved called with the created/updated task
   * @param {(task: object) => void} options.onGone called when an edited task no longer exists
   * @param {(number: number) => object|undefined} options.findByNumber resolves "#n" references
   * @param {(number: number) => void} options.onReference a reference link was followed
   * @param {() => void} options.onBack the Back button was pressed
   * @param {import("./history-tab.js").HistoryTab} options.history the History tab; follows the artifact shown
   * @param {import("./comments-tab.js").CommentsTab} options.comments the Comments tab; follows the artifact shown
   * @param {() => object|null} [options.states] the card state as the board knows it (`{title, states}`, ADR-097), for the rail's field
   * @param {() => object|null} [options.labels] the labels as the board knows them (`{labels}`, ADR-098), for the rail's field
   * @param {(task: object, files: {name: string, bytes: Uint8Array}[]) => Promise<void>} [options.afterCreate] called once the new card exists, with the Workbench files
   *   chosen for it (they were only in memory until now); the card stays whatever it does, so it reports a failure itself
   * @param {(detail: string) => boolean} [options.showProblems] shows the server's refusal of a field value at the field; true when it did
   */
  constructor({ modal, createTask, updateTask, onSaved, onGone, findByNumber, onReference, onBack, history, comments, states = () => null, labels = () => null, afterCreate = async () => {}, showProblems = () => false }) {
    super(modal);
    this.afterCreate = afterCreate;
    this.showProblems = showProblems;
    /** What the rail's entries collected for a card that is being created (parent, pipeline, stage, action, field values, pin, Workbench files): sent with the one create request. */
    this.cardDraft = emptyDraft();
    this.labels = labels;
    /** The labels chosen for a card that is being created (ids). */
    this.labelChoice = [];
    this.states = states;
    /** The state chosen for a card that is being created (an id); null: the default. */
    this.stateChoice = null;
    this.createTask = createTask;
    this.updateTask = updateTask;
    this.onSaved = onSaved;
    this.onGone = onGone;
    this.findByNumber = findByNumber;
    this.mode = "create";
    this.status = null; // the id of the lane a new card goes to (openCreate)
    /** The task being edited, or null when creating. */
    this.editing = null;
    /** Create-mode draft, parked while an edit is open. */
    this.draft = null;

    const root = this.root;
    this.titleInput = this.fields.get("title").control;
    this.bodyInput = this.fields.get("body").control;
    this.bodyBar = new MarkdownBar(this.bodyInput, { renderText: (piece) => renderReferences(piece, this.findByNumber) }); // Markdown (ADR-077)
    this.numberLabel = root.querySelector("[data-modal-number]");
    /** The right edge of the header, from the close button to the left: the way back, the number (header-tools.js, a flexible icon list). */
    this.tools = headerTools(root);
    this.subtitle = root.querySelector("[data-modal-subtitle]");
    this.cardNav = root.querySelector("[data-card-nav]");
    this.laneField = root.querySelector('[data-card-field="lane"]');
    this.laneValue = root.querySelector("[data-lane-value]");
    this.laneTitle = "";
    this.parentField = root.querySelector('[data-card-field="parent"]');
    this.parentValue = root.querySelector("[data-parent-value]");
    this.stateField = root.querySelector('[data-card-field="state"]');
    this.stateValue = root.querySelector("[data-state-value]");
    this.labelsField = root.querySelector('[data-card-field="labels"]');
    this.labelsValue = root.querySelector("[data-labels-value]");
    this.panel = root.querySelector(".modal__panel");
    /** Height of the saved artifact's content without any limit; measured when it is opened. */
    this.fittedHeight = 0;
    /** The height the rail alone needs (see #railNeed). */
    this.railNeed = 0;
    this.view = root.querySelector("[data-task-view]");
    this.viewTitle = root.querySelector("[data-view-title]");
    this.viewBody = root.querySelector("[data-view-body]");
    this.viewPanel = this.viewTitle.parentElement;
    // the whole body in one click: the read-only view copies the text as written (Markdown source), the field its current value; the title has
    // no copy button (the owner removed it, ADR-096)
    this.copies = [attachCopy(this.viewBody, () => this.editing?.body ?? ""), attachCopy(this.bodyInput)];
    this.viewLabels = root.querySelector("[data-view-labels]");
    this.viewWarning = root.querySelector("[data-view-warning]");
    this.warned = null; // the notes of the last save, for the artifact they belong to
    /** An archived card is shown read only (ADR-071): the same window, nothing in it can change the card. */
    this.readOnly = false;
    this.backButton = root.querySelector("[data-view-back]");
    /** The button before the close button that leads back to where the card was asked for from (the board, for an archived card; ADR-095 add.1). */
    this.originButton = root.querySelector("[data-modal-origin]");
    this.origin = null;
    this.history = history;
    this.comments = comments;
    /** The plans of the slots of the tabs and of the blocks of the Details (ADR-131, addendum 29): null until the page has made them. */
    this.parts = { tabs: null, sections: null };
    /** The tab last used: kept while the page lives (not stored). Edit mode hides the tabs and keeps it. */
    this.tab = "details";
    this.tabs = new Tabs(root.querySelector("[data-tabs]"), (name) => this.#showTab(name));
    root.addEventListener("close", () => {
      if (!this.editing) this.cardDraft = emptyDraft(); // closing or cancelling drops what was collected, files included: nothing of it ever left the browser
      this.history.hide();
      this.comments.hide();
      this.setOrigin(null);
    });
    this.originButton?.addEventListener("click", () => this.origin?.());

    root.querySelector("[data-view-edit]").addEventListener("click", () => this.startEdit());
    this.#applyReadOnly();
    this.backButton.addEventListener("click", () => onBack());
    this.viewBody.addEventListener("click", (event) => {
      const link = event.target.closest("a[data-number]");
      if (!link) return;
      event.preventDefault();
      onReference(Number(link.dataset.number));
    });
    window.addEventListener("resize", () => this.#applyFit());
  }

  /** What a read-only window is: the attribute lets css/task-dialog.css hide what writes (the comment box and its Send,
   * the menus of the comments, Edit, Run); the rail's fields are switched off here; the rail shows "Remove from archive"
   * where Delete is (Archive keeps its place as a gap, so nothing else moves). */
  #applyReadOnly() {
    const on = this.readOnly;
    this.root.toggleAttribute("data-readonly", on);
    this.root.querySelector("[data-view-edit]").hidden = on;
    this.root.querySelector('[data-card-action="run"]').hidden = on;
    for (const field of this.cardNav?.querySelectorAll("[data-card-field]") ?? []) field.disabled = on;
    this.subtitle.disabled = on;
    const entry = (action) => this.cardNav?.querySelector(`[data-card-action="${action}"]`)?.closest("li");
    if (entry("archive")) entry("archive").style.visibility = on ? "hidden" : "";
    if (entry("delete")) entry("delete").hidden = on;
    if (entry("unarchive")) entry("unarchive").hidden = !on;
    const pin = this.cardNav?.querySelector('[data-card-action="pin"]');
    if (pin) pin.disabled = on; // an archived card is read only: the server answers 409 `archived`
  }

  /** The rail's "Pin card" / "Unpin card" entry for the card shown (ADR-108): its words follow the card's pin (the draft's, for a card that is being created). */
  showPin() {
    const pin = this.cardNav?.querySelector('[data-card-action="pin"]');
    if (!pin) return;
    const { pressed: pinned, key } = pinView(this.editing ?? this.cardDraft); // a card that is being created is pinned by the draft
    pin.dataset.pinned = String(pinned);
    pin.setAttribute("aria-pressed", String(pinned)); // the entry is a toggle: components.css draws a pressed one like every other toggle
    this.tools?.set("pin", pinned); // the icon of the board's card, between the number and the close button
    pin.title = t(`${key}.tooltip`);
    pin.querySelector(".nav-link__label").textContent = t(`${key}.label`);
  }

  /** The card shown was pinned or unpinned (the caller saved it); a card that is being created only remembers it for the create request. */
  setPinned(pinned) {
    if (this.editing) this.editing = { ...this.editing, pinned };
    else this.cardDraft = withPinned(this.cardDraft, pinned);
    this.showPin();
  }

  /** The card that is being created has this parent (an id, or `null`); the caller shows its title with `setParent`. */
  setDraftParent(parentId) {
    this.cardDraft = withParent(this.cardDraft, parentId);
  }

  /** The card that is being created starts with this pipeline, stage and action. */
  setDraftTarget(target) {
    this.cardDraft = withTarget(this.cardDraft, target);
  }

  /** The Workbench files chosen for the card that is being created. */
  setDraftFiles(files) {
    this.cardDraft = withFiles(this.cardDraft, files);
  }

  /** The field values of the rail are collected for the card that is being created instead of saved: returns the draft as the rail reads a card. */
  collectFields(values) {
    this.cardDraft = withFields(this.cardDraft, values);
    return draftCard(this.cardDraft);
  }

  /** Open in create mode for a lane. The draft is kept if the user dismissed the dialog earlier. */
  openCreate(status, laneTitle, hue) {
    this.#leaveEditMode();
    this.readOnly = false;
    this.#applyReadOnly();
    this.status = status;
    this.stateChoice = null;
    this.labelChoice = [];
    this.cardDraft = emptyDraft();
    this.setParent(null);
    this.mode = "create";
    this.#present(t("dialog.create_artifact"));
    this.#unfit();
    this.#showNumber(null);
    this.setLane(status, laneTitle, hue);
    this.showState();
    this.showLabels();
    this.showPin();
    this.modal.open();
  }

  /** Open an existing artifact for reading (references are links); `canGoBack` shows the Back button.
   * `readOnly` (an archived card): the rail's fields and the Edit, Run, comment and Delete controls are off, and
   * "Remove from archive" takes the place of Delete. An object that is no card (no id, lane or title) is not shown: nothing changes and it answers `false`. */
  openView(task, laneTitle, hue, parentTitle = null, canGoBack = false, { readOnly = false } = {}) {
    if (!canShowCard(task, { archived: readOnly })) return false;
    this.setOrigin(null); // a way in that is not the one that asks for a way back
    this.readOnly = readOnly;
    this.#applyReadOnly();
    this.editing = task;
    this.backButton.hidden = !canGoBack;
    this.setLane(task.lane_id, laneTitle, hue);
    this.setParent(parentTitle);
    this.showState();
    this.showLabels();
    this.showPin();
    this.#showNumber(task.number);
    this.#showView();
    if (!this.modal.isOpen) this.modal.open();
    this.tabs.select("details", { notify: false }); // the size is fitted to the Details content
    this.#fit();
    this.tabs.select(this.tab, { notify: false });
    this.view.dataset.tab = this.tab;
    this.history.show(task);
    this.comments.show(task);
    return true;
  }

  /** The plans of the slots `openartifact.artifact-dialog.tabs` and `.sections`, made once by the page (dialog-parts.js); a card that is shown already is drawn again. */
  setParts(parts) {
    this.parts = parts;
    if (this.mode === "view" && this.modal.isOpen) this.#showParts();
  }

  /** The foreign parts of the tabs and of the Details blocks get the card shown. */
  #showParts() {
    const task = this.editing;
    if (!task) return;
    showParts(this.parts.tabs, task, (key) => document.getElementById(`artifact-panel-${key}`), DIALOG_TABS_SLOT);
    showParts(this.parts.sections, task, (key) => this.root.querySelector(`[data-artifact-section="${key}"]`), DIALOG_SECTIONS_SLOT);
  }

  /** Show a button before the close button with `label` that runs `go` (the way back to where the card was asked for from), or none (`null`).
   * It is dropped when the window closes and when another card is opened. */
  setOrigin(label, go = null) {
    this.origin = label ? go : null;
    if (!this.originButton) return;
    this.originButton.textContent = label ?? "";
    this.tools.set("origin", Boolean(label));
  }

  /** Switch to a tab from code (a link in another tab); what selecting it by hand does follows. */
  openTab(name) {
    this.tabs.select(name, { notify: false });
    this.#showTab(name);
  }

  #showTab(name) {
    this.tab = name;
    this.view.dataset.tab = name;
    if (name === "comments") this.comments.scrollToEnd();
  }

  /** Update the read-only view when the artifact (or what it references) changed elsewhere. */
  refreshView(task) {
    if (this.mode !== "view" || this.editing?.id !== task.id) return;
    this.editing = task;
    this.#showView();
    this.showLabels();
    this.showPin();
  }

  /** Switch from the read-only view to the form. */
  /** The fields are set without an input event: the copy button of the body looks again at what it holds. */
  setValues(values) {
    super.setValues(values);
    for (const copy of this.copies ?? []) copy.refresh();
  }

  startEdit() {
    const task = this.editing;
    if (!task || this.mode !== "view" || this.readOnly || bodyOmitted(task)) return; // a record without its text would save an empty one
    this.draft ??= this.snapshot();
    this.setValues({ title: task.title, body: task.body ?? "" });
    this.mode = "edit";
    this.#present(t("tasks.artifact_dialog.edit_artifact"), t("common.save"));
    this.titleInput.focus();
  }

  /** Cancel in edit mode goes back to the view instead of closing. */
  cancel() {
    if (this.mode === "edit") this.#showView();
    else super.cancel();
  }

  /** Saving an edit stays open: it returns to the view. */
  get closesOnSuccess() {
    return this.mode !== "edit";
  }

  async submit() {
    if (this.mode === "edit" && !this.busy && this.validate() && !this.#changed()) {
      this.#showView(); // nothing to save
      return;
    }
    await super.submit();
  }

  showError(error) {
    if (this.mode === "create" && error.status === 422 && error.detail && this.showProblems(error.detail)) {
      this.setError(t("tasks.artifact_dialog.field_refused")); // the field named by the server shows its own message; the dialog stays open with every value
      return;
    }
    if (this.mode === "edit" && error.status === 404) {
      // Deleted elsewhere in the meantime.
      const task = this.editing;
      this.#leaveEditMode();
      this.modal.close();
      this.onGone(task);
      return;
    }
    super.showError(error);
  }

  #changed() {
    const { title, body } = this.#editValues(this.values());
    return title !== this.editing.title || body !== (this.editing.body ?? null);
  }

  #editValues({ title, body }) {
    return { title, body: body.trim() || null };
  }

  async #create({ title, body }) {
    const draft = this.cardDraft;
    const created = await this.createTask({ title, body, status: this.status, ...(this.stateChoice ? { state: this.stateChoice } : {}), ...(this.labelChoice.length ? { labels: this.labelChoice } : {}), ...createPayload(draft) }); // the fields' defaults fill the rest
    this.onSaved(created);
    await this.afterCreate(created, draft.files); // the files go to the card that exists now, one request each
  }

  async #save(values) {
    const answer = await this.updateTask(this.editing.id, this.#editValues(values));
    const { artifact: saved, warned } = rememberWarnings(answer);
    this.warned = warned;
    this.editing = saved;
    this.#showView();
    this.onSaved(saved);
  }

  /** Size the dialog again from its content: the rail got taller or shorter (the fields opened or closed). A
   * dialog of a saved artifact grows with what it holds, up to the window; beyond that the body or the rail scrolls. */
  refit() {
    if (this.modal.isOpen && this.panel.classList.contains("modal__panel--fit")) this.#fit();
  }

  /** Size the dialog from the content of the artifact just opened; view and edit keep that size. */
  /** Size the dialog once from its content (see .modal__panel--fit): the smallest height whose
   * resulting width (0.62 x height, within the limits) lets the content fit, at most 90 % of the window. */
  #fit() {
    this.#unfit();
    this.panel.classList.add("modal__panel--fit");
    this.railNeed = this.#railNeed();
    const limit = this.#limit();
    if (this.#contentHeightAt(limit) > limit) {
      this.fittedHeight = limit; // more than the window allows: the body scrolls
    } else {
      // the content's height falls as the height (so the width) grows: find where they meet
      let low = 0;
      let high = limit;
      for (let i = 0; i < 10 && high - low > 4; i++) {
        const middle = Math.floor((low + high) / 2);
        if (this.#contentHeightAt(middle) <= middle) high = middle;
        else low = middle;
      }
      this.fittedHeight = Math.min(Math.max(high + FIT_SLACK, MIN_FIT_HEIGHT), limit); // slack: rounding between measuring and the fixed layout
    }
    this.#applyFit();
  }

  /** The height the rail alone needs: its natural height under the header (it is the least the dialog is high). */
  #railNeed() {
    this.panel.dataset.measuring = "";
    const layout = this.panel.querySelector(".modal__layout");
    const need = this.panel.offsetHeight - layout.offsetHeight + layout.querySelector("[data-card-nav]").offsetHeight;
    delete this.panel.dataset.measuring;
    return need;
  }

  /** The most the dialog may be high: AVAILABLE_HEIGHT of the window, or what its rail needs when that is more, up to the whole
   * window within the dialog's margin; a rail higher than that scrolls in the highest dialog the window allows. So a rail with
   * more entries never gets a lower dialog than one with fewer (the dialog fell back to the usual height for such a rail before). */
  #limit() {
    const usual = Math.floor(window.innerHeight * AVAILABLE_HEIGHT);
    const room = Math.floor(window.innerHeight - 2 * parseFloat(getComputedStyle(this.panel.closest(".modal")).paddingTop));
    return Math.max(usual, Math.min(Math.ceil(this.railNeed), room));
  }

  /** The height the content needs when the dialog's height (and so its width) is `height`. */
  #contentHeightAt(height) {
    this.panel.style.setProperty("--fit-h", `${height}px`);
    this.panel.dataset.measuring = "";
    const needed = this.panel.offsetHeight;
    delete this.panel.dataset.measuring;
    return needed;
  }

  #unfit() {
    this.panel.classList.remove("modal__panel--fit");
    this.panel.style.removeProperty("--fit-h");
  }

  /** Height: the fitted one, but at most the limit (see #limit). The width follows in CSS. */
  #applyFit() {
    if (!this.panel.classList.contains("modal__panel--fit")) return;
    const height = Math.min(this.fittedHeight, this.#limit());
    this.panel.style.setProperty("--fit-h", `${height}px`);
  }

  #showView() {
    const task = this.editing;
    this.mode = "view";
    this.#present(t("executions.artifact"), t("common.save"));
    this.viewTitle.textContent = task.title;
    this.viewTitle.classList.toggle("task-view__title--done", Boolean(task.marks?.done)); // the rules of the lane and the board (ADR-071)
    // a part the layout may hide (openartifact.artifact-dialog.sections); a card that waits for its children says so in the same row (ADR-182)
    if (this.viewLabels) drawLabels(this.viewLabels, [...(task.marks?.labels ?? []), ...waitingLabels(task, waitingText)]);
    const panel = this.viewPanel; // the colour of the rules frames the details, as it does the card on the board
    applyColour(panel, task.marks?.colour);
    applyFormat(this.viewTitle, task.marks?.format?.title); // the format of the title follows the card into its dialog; the body is Markdown and keeps its own look

    const segments = bodySegments(task); // only while the personal setting marks resolved references
    this.viewBody.replaceChildren(renderBody(bodyText(task), this.findByNumber, { segments })); // Markdown, with the links and marks inside (ADR-077)
    this.#legend().show(Boolean(segments));

    const notes = warningsFor(this.warned, task);
    if (this.viewWarning) {
      this.viewWarning.hidden = notes.length === 0;
      this.viewWarning.textContent = notes.length ? [t("tasks.body.saved_with_notes"), ...notes].join("\n") : "";
    }
    // the copy button of the read-only body looks at the new text NOW, not when the observer's microtask runs: it reserves room at the
    // right (`.has-copy`), which changes how the text wraps, and the dialog is measured right after this (#fit)
    this.copies[0].refresh();
    this.#showParts();
  }

  /** The legend in the foot of the rail (next to its expand button), made once. */
  #legend() {
    if (!this.legend) {
      this.legend = new ResolvedLegend();
      document.querySelector("#card-nav .card-nav__foot")?.append(this.legend.element);
    }
    return this.legend;
  }

  /** What the dialog shows, for the assistant when it asks (card #289, assistant/ui-context.js): the open card with its title and body, else nothing. */
  screen() {
    const task = this.editing;
    if (!this.modal.isOpen || !task || this.mode === "create") return null;
    return {
      subject: { kind: "card", number: task.number, id: task.id, name: task.title },
      texts: [
        { kind: "card_title", label: "Title", text: task.title },
        { kind: "card_body", label: "Body", text: bodyText(task) },
      ],
    };
  }

  /** The artifact number in the header (only for saved artifacts). */
  #showNumber(number) {
    if (!this.numberLabel) return;
    this.tools.set("number", number != null);
    this.numberLabel.textContent = number == null ? "" : `#${number}`;
    this.numberLabel.title = t("tasks.artifact_dialog.artifact_number_reference_as_number", { number });
  }

  /** Show the parent of the task being edited (null = none). */
  setParent(parentTitle) {
    if (this.parentValue) this.parentValue.textContent = parentTitle ?? t("tasks.artifact_dialog.none");
    this.parentField?.setAttribute("aria-label", t("tasks.artifact_dialog.parent_change", { parent: parentTitle ?? t("common.none") }));
  }

  /** The id of the state shown: the card's, the one chosen for a new card, or the default. */
  currentStateId() {
    const states = this.states();
    return this.editing?.state_id ?? this.stateChoice ?? states?.states.find((s) => s.is_default)?.id ?? null;
  }

  /** Show the state in the rail's field: its name as the value, the title of the field (the owner's word, not translated) as the label. */
  showState() {
    const states = this.states();
    if (!this.stateField || !states) return;
    const state = states.states.find((s) => s.id === this.currentStateId());
    const title = states.title?.trim() || t("nav.state.label");
    const key = this.stateField.querySelector(".card-nav__key");
    if (key) key.textContent = title;
    if (this.stateValue) this.stateValue.textContent = state?.name ?? t("tasks.artifact_dialog.none");
    applyTone(this.stateField, { tone: state?.tone, hex: state?.hex });
    this.stateField.setAttribute("aria-label", t("tasks.artifact_dialog.state_change", { title, state: state?.name ?? t("common.none") }));
  }

  /** Remember the state chosen for a card that is being created, or the new state of the card being edited (the caller saved it). */
  setState(stateId) {
    if (this.editing) this.editing = { ...this.editing, state_id: stateId };
    else this.stateChoice = stateId;
    this.showState();
  }

  /** The ids of the labels the card shown carries: the card's own, or the choice made for a card that is being created. */
  currentLabelIds() {
    return this.editing ? (this.editing.labels ?? []).map((l) => l.id) : this.labelChoice;
  }

  /** Show the labels in the rail's field: the names of the ones the card carries (the names come from the board's list, so a rename shows at once). */
  showLabels() {
    const defined = this.labels();
    if (!this.labelsField || !defined) return;
    const ids = new Set(this.currentLabelIds());
    const names = defined.labels.filter((l) => ids.has(l.id)).map((l) => l.name);
    const text = names.length ? names.join(", ") : t("tasks.artifact_dialog.none");
    if (this.labelsValue) this.labelsValue.textContent = text;
    this.labelsField.setAttribute("aria-label", t("tasks.artifact_dialog.labels_change", { labels: names.length ? names.join(", ") : t("common.none") }));
  }

  /** Remember the labels chosen for a card that is being created, or the new labels of the card being edited (the caller saved them). */
  setLabelIds(ids) {
    const defined = this.labels()?.labels ?? [];
    if (this.editing) this.editing = { ...this.editing, labels: defined.filter((l) => ids.includes(l.id)).map(({ id, name, tone, hex }) => ({ id, name, tone, hex })) };
    else this.labelChoice = ids;
    this.showLabels();
  }

  /** Lane of the task being edited, or the target lane of a new task. */
  currentStatus() {
    return this.editing ? this.editing.lane_id : this.status;
  }

  /** Show (and remember) the lane. Moving an existing task is the caller's job. */
  setLane(status, laneTitle, hue = "1") {
    if (this.editing) this.editing = { ...this.editing, status };
    else this.status = status;
    this.laneTitle = laneTitle;
    this.subtitle.textContent = this.editing ? t("tasks.artifact_dialog.lanetitle", { laneTitle }) : t("tasks.artifact_dialog.adding_lanetitle", { laneTitle });
    this.subtitle.setAttribute("aria-label", t("tasks.artifact_dialog.lane_lanetitle_change_lane", { laneTitle }));
    this.subtitle.dataset.laneHue = String(hue);
    if (this.laneField) this.laneField.dataset.laneHue = String(hue);
    if (this.laneValue) this.laneValue.textContent = laneTitle;
    this.laneField?.setAttribute("aria-label", t("tasks.artifact_dialog.lane_lanetitle_change_lane", { laneTitle }));
  }

  #leaveEditMode() {
    if (!this.editing) return;
    this.editing = null;
    if (this.draft) {
      this.setValues(this.draft);
      this.draft = null;
    }
  }

  /** Heading, submit text and target for the current mode; shows the form or the view. */
  #present(title, submitLabel) {
    const editing = this.mode === "edit";
    this.present({ title, submitLabel, onSubmit: (values) => (editing ? this.#save(values) : this.#create(values)) });
    const showView = this.mode === "view";
    this.view.hidden = !showView;
    this.form.hidden = showView;
    if (this.mode === "create") this.backButton.hidden = true;
    if (!showView) this.bodyBar.reset(); // the form opens on the field, not on the preview
    if (this.cardNav) this.cardNav.dataset.context = this.editing ? "edit" : "create"; // the rail is the same: the entries that only a saved artifact has (data-nav-only) are hidden by css while one is created (ADR-114)
  }
}
