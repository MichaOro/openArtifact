/* The window that answers a question to the user (ADR-103), a form manifest (`ui/forms/answer.yaml`) in the shared manifest dialog: the question read
 * only (Markdown) and the answer (the same Markdown field as the comment box) on the left, and on the RIGHT the same collapsible card navigation as the
 * artifact dialog with the shared START TARGET (components/start-target-rail.js): Pipeline, Stage and Action, all three empty and required. The person who
 * answers knows the next step and chooses it every time, so nothing is preselected, not even where the card stands. The button says "Answer and
 * continue" and is greyed until the answer and all three are filled in (`question-model.js`). The request goes through `answerQuestion`; when the
 * start is refused the window stays open with the reason and keeps what was typed. The window never changes the card: the rail only reports. */
import { CollapsibleNav } from "../components/collapsible-nav.js";
import { LanePicker } from "../components/lane-picker.js";
import { ManifestDialog } from "../components/manifest-dialog.js";
import { StartTargetRail } from "../components/start-target-rail.js";
import { emptyTarget, isComplete } from "../components/start-target-model.js";
import { listGraphs } from "../editor/api.js";
import { KEYS } from "../storage.js";
import { answerQuestion } from "./comments-api.js";
import { listStages } from "./api.js";
import { answerPlan } from "./question-model.js";
import { t } from "../i18n.js";

export class AnswerWindow {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal the markup of components/manifest_modal.html with a rail
   * @param {(options: object) => void} options.confirm
   * @param {(result: {comment: object, run: object}, taskId: string) => void} [options.onAnswered]
   */
  constructor({ modal, confirm, onAnswered = () => {} }) {
    this.dialog = new ManifestDialog(modal, { form: "answer", confirm });
    this.onAnswered = onAnswered;
    const rail = this.dialog.rail;
    // the rail opens expanded here (the person finds the three entries at once) and remembers what he chose; the popover list lives in this window
    // (an element of the artifact dialog would be below it)
    this.nav = new CollapsibleNav(rail, rail.querySelector("[data-card-nav-toggle]"), KEYS.answerRail, undefined, null, "expanded");
    this.target = new StartTargetRail({
      rail,
      picker: new LanePicker({ container: this.dialog.root }),
      loadPipelines: () => listGraphs("pipeline"),
      loadChain: (pipelineId) => listStages(pipelineId),
      autofill: false, // nothing is ever filled in for the person
      onChange: () => this.#sync(),
      onError: (message) => (this.loadError = message || t("tasks.answer.pipelines_could_not_be_loaded")),
    });
    this.loadError = "";
  }

  /**
   * Open the window for one open question of a card.
   * @param {{id: string, number: number}} task
   * @param {{id: string, body: string}} question
   */
  async open(task, question) {
    // the lists first: an entry that is clicked before the pipelines are there offers nothing (the window clears its error line when it opens, so a
    // failure is shown after that)
    this.loadError = "";
    await this.target.load(true);
    await this.target.setTarget(emptyTarget()); // all three empty: no default, no suggestion
    await this.dialog.open({
      title: t("tasks.answer.title", { number: task.number }),
      values: { question: question.body, text: "" },
      submitLabel: t("tasks.answer.submit"),
      normalize: () => this.#sync(),
      onSubmit: async (values) => {
        const target = this.target.value;
        if (!isComplete(target)) throw new Error(t("tasks.answer.choose_target"));
        const result = await answerQuestion(task.id, question.id, { text: values.text, ...target });
        this.onAnswered(result, task.id);
      },
    });
    if (this.loadError) this.dialog.setError(this.loadError);
    this.#sync();
  }

  /** The button is greyed until the answer and all three entries of the rail are filled in. */
  #sync() {
    const button = this.dialog.root.querySelector("[data-submit]");
    if (button) button.disabled = !answerPlan({ text: this.dialog.values?.text ?? "", ...this.target.value }).canSend;
  }
}
