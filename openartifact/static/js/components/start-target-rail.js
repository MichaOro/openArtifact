/* The START TARGET as three rail entries: Pipeline, Stage and Action, the target a run is handed over to. ONE module for every place that
 * picks it, so it is plugged in and not programmed again:
 *
 *   - the rail of the artifact dialog (tasks/processing.js, the card's own pipeline, stage and action, started where the card stands:
 *     `autofill`), and
 *   - the rail of the window that answers a question (tasks/answer-window.js, ADR-103): all three empty, nothing suggested, the person
 *     chooses every time.
 *
 * The entries are the markup of the navigation (templates/components/nav.html: icon, small label, value with its dot, `data-card-field`), drawn by
 * the server from the registry (web/navigation.py); this module binds them. It owns the cascade (components/start-target-model.js: a new pipeline
 * clears stage and action, a new stage clears the action), opens the same popover list as the other rail fields (components/lane-picker.js) and
 * REPORTS a change; what a change means (saving the card, filling a window) is the caller's, so the module never writes anything itself.
 *
 *   const target = new StartTargetRail({ rail, picker, loadPipelines, loadChain, autofill: false, onChange: (value, key) => ... });
 *   await target.load();            // the pipelines (once)
 *   await target.setTarget({ pipeline: "", stage: "", action: "" });
 *   target.value                    // {pipeline, stage, action}   target.complete   target.render()
 */
import { afterChange, choices, emptyTarget, isComplete, LEVELS, names, settle } from "./start-target-model.js";
import { t } from "../i18n.js";

/** The name of each level, as the aria label of its entry says it. */
const LEVEL_LABEL = { pipeline: () => t("common.pipeline"), stage: () => t("nav.stage.label"), action: () => t("nav.action.label") };

export class StartTargetRail {
  /**
   * @param {object} options
   * @param {HTMLElement} options.rail an element that holds the three entries (`[data-card-field="pipeline|stage|action"]`)
   * @param {import("./lane-picker.js").LanePicker} options.picker the popover list of the rail's other fields
   * @param {() => Promise<{id: string, name: string}[]>} options.loadPipelines
   * @param {(pipelineId: string) => Promise<object[]>} options.loadChain the stages of a pipeline with their actions
   * @param {boolean} [options.autofill] a missing stage becomes the first stage and a missing action the first action (a card that is started
   *   where it stands); false: nothing is ever filled in (a window that wants the person to choose)
   * @param {string|null} [options.empty] the value of "not chosen": `""` (default) or `null`
   * @param {(value: object, key: string, owner: unknown) => void} [options.onChange] the person picked a level; `value` is the settled target, `owner` what `target.owner` was when the list opened
   * @param {() => boolean} [options.isLocked] a pick is ignored while this is true (the card is being processed)
   * @param {(message: string) => void} [options.onError]
   */
  constructor({ rail, picker, loadPipelines, loadChain, autofill = false, empty = "", onChange = () => {}, isLocked = () => false, onError = () => {} }) {
    this.picker = picker;
    this.loadPipelinesFn = loadPipelines;
    this.loadChainFn = loadChain;
    this.autofill = autofill;
    this.empty = empty;
    this.onChange = onChange;
    this.isLocked = isLocked;
    this.onError = onError;
    this.pipelines = [];
    this.chains = new Map(); // pipeline id -> its stages with their actions
    this.owner = null; // whatever the caller says the target belongs to (a card id); handed back with every change
    this.value = { ...emptyTarget(), ...(empty === null ? { pipeline: null, stage: null, action: null } : {}) };
    this.fields = Object.fromEntries(LEVELS.map((key) => [key, rail.querySelector(`[data-card-field="${key}"]`)]));
    this.values = Object.fromEntries(LEVELS.map((key) => [key, rail.querySelector(`[data-${key}-value]`)]));
    for (const key of LEVELS) this.fields[key].addEventListener("click", (event) => this.#pick(key, event.currentTarget));
  }

  /** All three chosen. */
  get complete() {
    return isComplete(this.value);
  }

  /** The pipelines, loaded once (a failure is reported and leaves the list empty). */
  async load(reload = false) {
    if (this.pipelines.length && !reload) return;
    try {
      this.pipelines = await this.loadPipelinesFn();
    } catch (error) {
      this.pipelines = [];
      this.onError(error?.message ?? "");
    }
  }

  /** The stages of a pipeline with their actions, kept once loaded; `[]` when they cannot be loaded. */
  async chain(pipelineId) {
    if (!pipelineId) return [];
    if (!this.chains.has(pipelineId)) {
      try {
        this.chains.set(pipelineId, await this.loadChainFn(pipelineId));
      } catch {
        return [];
      }
    }
    return this.chains.get(pipelineId);
  }

  /** A target made consistent with what exists (loads the stages it needs); nothing is shown or kept. */
  async settled(target) {
    const pipeline = target?.pipeline || this.empty;
    const chain = await this.chain(pipeline);
    return settle(
      { pipeline, stage: target?.stage || this.empty, action: target?.action || this.empty },
      { pipelines: this.pipelines, chain, autofill: this.autofill, empty: this.empty },
    );
  }

  /** Show a target (made consistent with what exists) without reporting a change. */
  async setTarget(target) {
    this.value = await this.settled(target);
    this.render();
    return this.value;
  }

  /** Show a target as it is, with its names (or `shown` instead): the caller keeps the target and has settled it. */
  display(target, shown = null) {
    this.value = { ...target };
    this.render(shown);
  }

  /** Write the names into the three entries; `shown` replaces them (a card whose run is going shows where the run is). */
  render(shown = null) {
    const text = shown ?? names(this.value, { pipelines: this.pipelines, chain: this.chains.get(this.value.pipeline) ?? [] });
    for (const key of LEVELS) {
      this.values[key].textContent = text[key];
      this.fields[key].setAttribute("aria-label", `${LEVEL_LABEL[key]()}: ${text[key]}`);
    }
  }

  async #pick(key, trigger) {
    if (this.isLocked()) return;
    const chain = await this.chain(this.value.pipeline);
    const owner = this.owner;
    const offer = choices({ pipelines: this.pipelines, chain, pipeline: this.value.pipeline, stage: this.value.stage })[key];
    if (!offer.length) return;
    this.picker.toggle({
      trigger,
      items: offer.map((item) => ({ ...item, selected: item.value === this.value[key] })),
      caption: key[0].toUpperCase() + key.slice(1),
      placement: "left",
      onSelect: async (value) => {
        const next = afterChange({ ...this.value, [key]: value }, key);
        const settled = await this.setTarget(next);
        this.onChange(settled, key, owner);
      },
    });
  }
}
