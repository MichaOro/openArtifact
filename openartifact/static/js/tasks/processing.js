/* Processing of an artifact in a pipeline: the Pipeline / Stage / Action fields and the Start / Stop
 * button of the dialog's rail, and the state of every run (kept current by `run.updated` events).
 * While a run is running the artifact is locked: lane, parent, pipeline, stage and action can only
 * be changed by the system, and the card cannot be moved or deleted. */
import { icon } from "../components/icons.js";
import { listGraphs } from "../editor/api.js";
import { getNeededFields, getNeededFieldsOfNew, listStages, startRun, stopRun } from "./api.js";
import { NEW_CARD } from "./create-draft-model.js";
import { attachTip } from "../components/info-tip.js";
import { reasonText, stopping } from "./needs-model.js";
import { t } from "../i18n.js";
import { currentStop, subscribeStop } from "../components/stop-state.js";
import { StartTargetRail } from "../components/start-target-rail.js";
import { createRunsReads } from "./runs-read-model.js";

const STATUS_TEXT = { running: "running", waiting: "waiting", stopped: "stopped", done: "done", failed: "failed" };

/** A run that works on the card: it runs, or it waits in the middle of its pipeline for the quota (ADR-128): the card stays locked either way. */
const isActive = (run) => run?.status === "running" || run?.status === "waiting";

export class ProcessingPanel {
  /**
   * @param {object} options
   * @param {HTMLElement} options.rail the card navigation of the dialog
   * @param {HTMLElement} options.button the Start / Stop button (in the footer of the dialog's reading view)
   * @param {import("../components/lane-picker.js").LanePicker} options.picker the popover list used by the other rail fields
   * @param {(taskId: string, locked: boolean) => void} options.onLock called when a task is locked or unlocked
   * @param {(message: string) => void} options.onError
   * @param {(needs: object[]) => void} [options.onNeeds] the card fields the chosen pipeline needs changed (the block of the rail draws them)
   * @param {(owner: string, target: object) => void} [options.onTarget] the person picked a pipeline, stage or action; `owner` is the card's id, or NEW_CARD for the
   *   card that is being created (its choice goes into the create request, nothing is started)
   */
  constructor({ rail, button, picker, onLock, onError, onNeeds = () => {}, onTarget = () => {} }) {
    this.picker = picker;
    this.onLock = onLock;
    this.onError = onError;
    this.onNeeds = onNeeds;
    this.onTarget = onTarget;
    this.needs = []; // the card fields the draft's pipeline needs, with what the open card has for them
    this.needsKey = ""; // "task:pipeline" the needs were asked for: an answer that comes late for another one is dropped
    this.runs = new Map();
    this.reads = createRunsReads(); // what a read of the runs may replace: not a run that changed after it was asked
    this.draft = new Map(); // task id -> {pipeline, stage, action} to start with
    this.touched = new Set(); // tasks whose fields show the user's choice instead of where the run is
    this.taskId = null;

    // the three entries are the shared start target (components/start-target-rail.js): the cascade, the lists and the names are its; what a
    // choice means here (the draft a run is started with) is this panel's
    this.target = new StartTargetRail({
      rail,
      picker,
      loadPipelines: () => listGraphs("pipeline"),
      loadChain: (pipelineId) => listStages(pipelineId),
      autofill: true, // a card is started where it stands, or at the first stage and action of its pipeline
      empty: null,
      isLocked: () => this.isLocked(this.taskId),
      onChange: (value, key, owner) => {
        const before = this.draft.get(owner)?.pipeline;
        this.draft.set(owner, value);
        this.touched.add(owner);
        this.onTarget(owner, value);
        if (this.taskId === owner) this.render();
        if (key === "pipeline" && value.pipeline !== before) this.refreshNeeds();
      },
      onError: () => this.onError(t("tasks.processing.pipelines_could_not_be_loaded")),
    });
    this.button = button;
    this.buttonLabel = button.querySelector("[data-run-label]");
    this.buttonIcon = this.button.querySelector(".icon");
    this.lockedFields = rail.querySelectorAll('[data-card-field="lane"], [data-card-field="parent"], [data-card-field="pipeline"], [data-card-field="stage"], [data-card-field="action"]');

    this.button.addEventListener("click", () => this.#toggle());
    // a start that stops for a field the card has no value for stays focusable and says why (aria-disabled + the shared tooltip), unlike the
    // other reasons below, which grey the button
    attachTip(this.button, () => (this.button.getAttribute("aria-disabled") === "true" ? reasonText(this.needs) : ""));
    // the emergency stop (ADR-076) is the page's shared state (banner and Executions switch read it too): Start is greyed while it is on
    subscribeStop(() => this.render());
  }

  isLocked(taskId) {
    return isActive(this.runs.get(taskId));
  }

  /** A read of the runs is asked now: give its token to `setRuns` with the answer and call `endRead` after that (or when it failed). */
  beginRead() {
    return this.reads.begin();
  }

  endRead() {
    this.reads.end();
  }

  /** Show the answer of a read: a run that changed since it was asked (an event, a start, a stop, a removal) stays as it is, and the answer of a read asked before one that was applied is dropped. */
  setRuns(runs, token) {
    const next = this.reads.merge(token, runs, this.runs);
    if (!next) return;
    const was = new Set([...this.runs].filter(([, r]) => isActive(r)).map(([id]) => id));
    this.runs = next;
    this.touched.clear();
    for (const id of new Set([...was, ...this.runs.keys()])) this.#changed(id, was.has(id));
  }

  /** Ask for the runs and show the answer. */
  async readRuns(request) {
    const token = this.beginRead();
    try {
      this.setRuns(await request(), token);
    } finally {
      this.endRead();
    }
  }

  upsert(run) {
    const wasLocked = this.isLocked(run.task_id);
    this.reads.changed(run.task_id);
    this.runs.set(run.task_id, run);
    this.touched.delete(run.task_id); // the fields follow the run again
    this.#changed(run.task_id, wasLocked);
  }

  remove(taskId) {
    const wasLocked = this.isLocked(taskId);
    this.reads.changed(taskId);
    this.runs.delete(taskId);
    this.draft.delete(taskId);
    this.touched.delete(taskId);
    this.#changed(taskId, wasLocked);
  }

  #changed(taskId, wasLocked) {
    if (this.isLocked(taskId) !== wasLocked) this.onLock(taskId, this.isLocked(taskId));
    this.onRun?.(taskId, this.runs.get(taskId) ?? null);
    if (taskId === this.taskId) this.render();
  }

  /** Show the fields for this artifact (null: none is open). */
  async show(taskId) {
    this.taskId = taskId;
    this.target.owner = taskId;
    if (this.needsKey && !this.needsKey.startsWith(`${taskId}:`)) {
      this.needs = []; // the needs of the card that was open must not show on this one
      this.needsKey = "";
      this.onNeeds([]);
    }
    if (!taskId) return;
    await this.target.load();
    await this.#ensureDraft(taskId);
    if (this.taskId === taskId) this.render();
  }

  /** Show the fields for the card that is being created: nothing is chosen (a pipeline is never suggested for it), and a choice is only reported (`onTarget`). */
  async showNew() {
    this.draft.set(NEW_CARD, { pipeline: null, stage: null, action: null });
    this.touched.delete(NEW_CARD);
    await this.show(NEW_CARD);
  }

  /** What would be started: where the artifact is, or else the first stage of its pipeline. */
  async #ensureDraft(taskId) {
    const run = this.runs.get(taskId);
    let draft = this.draft.get(taskId);
    if (run && !isActive(run) && !draft) {
      const resume = run.status === "stopped" || run.status === "failed";
      draft = { pipeline: run.root_pipeline_id, stage: resume ? run.resume_stage_id : null, action: resume ? run.resume_action_id : null };
    }
    const only = this.target.pipelines.length === 1 ? this.target.pipelines[0].id : null;
    this.draft.set(taskId, await this.target.settled(draft ?? { pipeline: only, stage: null, action: null }));
    await this.refreshNeeds();
  }

  /** Ask which card fields the draft's pipeline needs and what the card has for them; draws again when it differs. Called when the card is
   * shown, the pipeline is chosen and a field of the card was saved. A pipeline that needs none shows no block. */
  async refreshNeeds() {
    const taskId = this.taskId;
    const pipeline = taskId ? this.draft.get(taskId)?.pipeline : null;
    const key = pipeline ? `${taskId}:${pipeline}` : "";
    let needs = [];
    if (key) {
      try {
        needs = taskId === NEW_CARD ? await getNeededFieldsOfNew(pipeline) : await getNeededFields(taskId, pipeline);
      } catch {
        needs = []; // the server still refuses a start that would fail; the block just is not drawn
      }
    }
    if (this.taskId !== taskId || (this.draft.get(taskId)?.pipeline ?? null) !== (pipeline ?? null)) return; // another card or pipeline meanwhile
    this.needsKey = key;
    this.needs = needs;
    this.onNeeds(needs);
    this.render();
  }

  render() {
    const run = this.runs.get(this.taskId);
    const locked = isActive(run);
    const draft = this.draft.get(this.taskId) ?? {};
    // while a run exists the fields show where it is (following the flow into called pipelines), until the
    // user picks something to start with
    const following = run && !this.touched.has(this.taskId);
    this.target.display(draft, following ? { pipeline: run.pipeline_name, stage: run.stage_name ?? "–", action: run.action_name ?? "–" } : null);
    this.lockedFields.forEach((el) => {
      el.dataset.locked = String(locked);
      el.setAttribute("aria-disabled", String(locked));
    });
    const canStart = Boolean(draft.pipeline && draft.stage);
    const stopped = currentStop()?.active === true; // the server still refuses a start (409 stopped), this only says so first
    // a required card field without a value: the server refuses the start too (422 needed_fields); only for the pipeline the needs are for
    const lacking = !locked && canStart && !stopped && this.needsKey === `${this.taskId}:${draft.pipeline}` && stopping(this.needs).length > 0;
    this.button.dataset.state = locked ? "running" : "idle";
    this.button.classList.toggle("is-danger", locked); // Stop is a destructive look, from the catalog
    this.button.disabled = !locked && (!canStart || stopped);
    this.button.setAttribute("aria-disabled", String(lacking));
    this.buttonLabel.textContent = locked ? t("tasks.processing.stop_processing") : t("create_task.start_processing");
    this.button.title = locked ? t("tasks.processing.stop_processing") : stopped ? t("stop.start_disabled") : canStart && !lacking ? t("create_task.start_processing") : lacking ? "" : t("tasks.processing.choose_pipeline_first");
    this.buttonIcon.replaceWith(icon(locked ? "stop" : "play"));
    this.buttonIcon = this.button.querySelector(".icon");
  }

  async #toggle() {
    const taskId = this.taskId;
    if (!taskId || this.button.getAttribute("aria-disabled") === "true") return;
    try {
      if (this.isLocked(taskId)) {
        this.upsert(await stopRun(taskId));
      } else {
        const draft = this.draft.get(taskId);
        const started = await startRun(taskId, { pipeline_id: draft.pipeline, stage_id: draft.stage, action_id: draft.action });
        // a start that had to wait (202, ADR-129) has no run yet: the card says where it stands in the queue, and its execution is in the history
        if (started.status === "queued") return this.onError(t("tasks.processing.queued_at", { position: started.queue_position ?? 1 }));
        this.upsert(started);
      }
    } catch (error) {
      if (error.code === "stopped") return this.onError(t("stop.start_refused"));
      if (error.code === "needed_fields") {
        this.refreshNeeds();
        return this.onError(t("tasks.needs.refused"));
      }
      this.onError(error.code === "queued" ? t("tasks.processing.already_queued") : error.status === 409 ? t("tasks.processing.artifact_already_being_processed") : error.message || t("tasks.processing.did_not_work"));
    }
  }

  /** Short text for the card: the stage and the state. */
  static summary(run) {
    if (!run) return null;
    return `${run.stage_name ?? run.pipeline_name} · ${STATUS_TEXT[run.status]}`;
  }
}
