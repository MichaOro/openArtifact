/* The window that decides a yes/no question (ADR-105), a form manifest (`ui/forms/approval.yaml`) in the shared manifest dialog: the question read only
 * (Markdown) and an optional note (the same Markdown field as the comment box). There is no rail and no Pipeline, Stage or Action: the run goes on in the
 * pipeline that asked. The two buttons in the footer are the decision, "Reject" (normal) and "Approve" (primary); no confirmation question. The request goes
 * through `answerQuestion`; when the start is refused the window stays open with the reason and keeps the note. The window never changes the card. */
import { ManifestDialog } from "../components/manifest-dialog.js";
import { answerQuestion } from "./comments-api.js";
import { approvalRequest } from "./question-model.js";
import { t } from "../i18n.js";

export class ApprovalWindow {
  /**
   * @param {object} options
   * @param {import("../components/modal.js").Modal} options.modal the markup of components/manifest_modal.html (no rail)
   * @param {(options: object) => void} options.confirm
   * @param {(result: {comment: object, run: object}, taskId: string) => void} [options.onAnswered]
   */
  constructor({ modal, confirm, onAnswered = () => {} }) {
    this.dialog = new ManifestDialog(modal, { form: "approval", confirm });
    this.onAnswered = onAnswered;
  }

  /**
   * Open the window for one open yes/no question of a card.
   * @param {{id: string, number: number}} task
   * @param {{id: string, body: string}} question
   */
  async open(task, question) {
    await this.dialog.open({
      title: t("tasks.approval.title", { number: task.number }),
      values: { question: question.body, text: "" },
      submitLabel: t("tasks.approval.approve"),
      secondaryLabel: t("tasks.approval.reject"),
      onSubmit: async (values, which) => {
        const result = await answerQuestion(task.id, question.id, approvalRequest(which, values.text));
        this.onAnswered(result, task.id);
      },
    });
  }
}
