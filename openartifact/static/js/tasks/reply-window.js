/* The window that answers a free-text question that carries on in the pipeline that asked (ADR-150), a form manifest (`ui/forms/reply.yaml`) in the shared
 * manifest dialog: the question read only (Markdown) and the answer (the same Markdown field as the comment box, required). There is no rail and no Pipeline,
 * Stage or Action: the run goes on from the node that asked. The one button says "Answer" and is greyed until there is an answer (`question-model.js`
 * `replyPlan`). The request goes through `answerQuestion`; when the start is refused the window stays open with the reason and keeps what was typed.
 * The window never changes the card. */
import { ManifestDialog } from "../components/manifest-dialog.js";
import { answerQuestion } from "./comments-api.js";
import { replyPlan } from "./question-model.js";
import { t } from "../i18n.js";

export class ReplyWindow {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal the markup of components/manifest_modal.html (no rail)
   * @param {(options: object) => void} options.confirm
   * @param {(result: {comment: object, run: object}, taskId: string) => void} [options.onAnswered]
   */
  constructor({ modal, confirm, onAnswered = () => {} }) {
    this.dialog = new ManifestDialog(modal, { form: "reply", confirm });
    this.onAnswered = onAnswered;
  }

  /**
   * Open the window for one open free-text question of a card that carries on in its pipeline.
   * @param {{id: string, number: number}} task
   * @param {{id: string, body: string}} question
   */
  async open(task, question) {
    await this.dialog.open({
      title: t("tasks.reply.title", { number: task.number }),
      values: { question: question.body, text: "" },
      submitLabel: t("tasks.reply.submit"),
      normalize: () => this.#sync(),
      onSubmit: async (values) => {
        const result = await answerQuestion(task.id, question.id, { text: values.text });
        this.onAnswered(result, task.id);
      },
    });
    this.#sync();
  }

  /** The button is greyed until there is an answer. */
  #sync() {
    const button = this.dialog.root.querySelector("[data-submit]");
    if (button) button.disabled = !replyPlan({ text: this.dialog.values?.text ?? "" }).canSend;
  }
}
