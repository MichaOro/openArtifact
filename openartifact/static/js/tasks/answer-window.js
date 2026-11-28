/* The window that answers a question to the user (ADR-103), a form manifest (`ui/forms/answer.yaml`) in the shared manifest dialog: the question read
 * only (Markdown), the answer (the same Markdown field as the comment box) and three REQUIRED pickers, Pipeline, Stage and Action, that start empty:
 * the person who answers knows the next step and chooses it every time, so nothing is preselected, not even where the card stands. The button
 * says "Answer and continue" and is greyed until the answer and all three are filled in (`question-model.js`). The request goes through
 * `answerQuestion`; when the start is refused the window stays open with the reason and keeps what was typed. */
import { ManifestDialog } from "../components/manifest-dialog.js";
import { listGraphs } from "../editor/api.js";
import { answerQuestion } from "./comments-api.js";
import { listStages } from "./api.js";
import { afterChange, answerPlan, choices } from "./question-model.js";
import { t } from "../i18n.js";

export class AnswerWindow {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal the markup of components/manifest_modal.html
   * @param {(options: object) => void} options.confirm
   * @param {(result: {comment: object, run: object}, taskId: string) => void} [options.onAnswered]
   */
  constructor({ modal, confirm, onAnswered = () => {} }) {
    this.dialog = new ManifestDialog(modal, { form: "answer", confirm });
    this.onAnswered = onAnswered;
    this.pipelines = [];
    this.chains = new Map(); // pipeline id -> its stages with their actions
    this.overrides = {};
  }

  /**
   * Open the window for one open question of a card.
   * @param {{id: string, number: number}} task
   * @param {{id: string, body: string}} question
   */
  async open(task, question) {
    this.values = { question: question.body, text: "", pipeline: "", stage: "", action: "" };
    try {
      this.pipelines = await listGraphs("pipeline");
    } catch (error) {
      this.pipelines = [];
      this.dialog.setError(error.message || t("tasks.answer.pipelines_could_not_be_loaded"));
    }
    this.#choices();
    await this.dialog.open({
      title: t("tasks.answer.title", { number: task.number }),
      values: this.values,
      overrides: this.overrides,
      submitLabel: t("tasks.answer.submit"),
      normalize: (values, key) => this.#changed(values, key),
      onSubmit: async (values) => {
        const result = await answerQuestion(task.id, question.id, {
          text: values.text,
          pipeline: values.pipeline,
          stage: values.stage,
          action: values.action,
        });
        this.onAnswered(result, task.id);
      },
    });
    this.#sync();
  }

  /** What the pickers offer for what is chosen so far, as the options the form's `select` widget takes (an empty first option is the "choose"). */
  #choices() {
    const values = this.dialog.values ?? this.values;
    const chain = this.chains.get(values.pipeline) ?? [];
    const offer = choices({ pipelines: this.pipelines, chain, pipeline: values.pipeline, stage: values.stage });
    const placeholder = { value: "", label: t("tasks.answer.choose") };
    this.overrides.pipeline = { options: [placeholder, ...offer.pipeline] };
    this.overrides.stage = { options: [placeholder, ...offer.stage] };
    this.overrides.action = { options: [placeholder, ...offer.action] };
  }

  #changed(values, key) {
    Object.assign(values, afterChange(values, key));
    if (key === "pipeline" && values.pipeline && !this.chains.has(values.pipeline)) {
      const pipeline = values.pipeline;
      listStages(pipeline)
        .then((chain) => this.chains.set(pipeline, chain))
        .catch((error) => this.dialog.setError(error.message))
        .finally(() => this.#redraw());
    }
    if (key === "pipeline" || key === "stage") this.#redraw();
    this.#sync();
  }

  #redraw() {
    this.#choices();
    this.dialog.formView?.render();
    this.#sync();
  }

  /** The button is greyed until the answer and all three pickers are filled in. */
  #sync() {
    const button = this.dialog.root.querySelector("[data-submit]");
    if (button) button.disabled = !answerPlan(this.dialog.values ?? {}).canSend;
  }
}
