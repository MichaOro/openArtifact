/* The alert bar of a page (templates/components/alert.html): a message with an optional Retry, which a message may turn into an action of its own (Undo). */

export class AlertBar {
  /** @param {HTMLElement} root the element with [data-alert] */
  constructor(root = document.querySelector("[data-alert]")) {
    this.root = root;
    this.text = root.querySelector("[data-alert-text]");
    this.retryButton = root.querySelector("[data-alert-retry]");
    this.timer = null;
    this.action = null; // what the button of the message on show does instead of Retry (null: Retry)
    this.retryLabel = this.retryButton?.textContent ?? "";
  }

  /** @param {() => void} callback what Retry does */
  onRetry(callback) {
    this.retryButton?.addEventListener("click", () => (this.action ?? callback)());
  }

  /**
   * @param {string} message
   * @param {{retry?: boolean, retryLabel?: string, action?: () => void, autoHide?: number, tone?: "info"}} options retry: offer Retry; action: the button does this instead of
   *   what Retry does, for this message only (it also offers the button); autoHide: hide after
   *   this many ms; tone "info": a message that is news, not an error: a calm colour, and it floats above an open
   *   window (the popover layer), because a window's backdrop would cover the bar and the news would go unseen
   */
  show(message, { retry = false, retryLabel = "", action = null, autoHide = 0, tone = "" } = {}) {
    this.#closePopover();
    this.action = action;
    retry ||= Boolean(action);
    this.text.textContent = message;
    if (tone) this.root.dataset.tone = tone;
    else delete this.root.dataset.tone;
    const floats = tone === "info" && typeof this.root.showPopover === "function";
    if (floats) this.root.setAttribute("popover", "manual");
    else this.root.removeAttribute("popover");
    if (this.retryButton) {
      this.retryButton.hidden = !retry;
      this.retryButton.textContent = retryLabel || this.retryLabel; // another label, e.g. "Refresh"
    }
    this.root.hidden = false;
    if (floats) this.root.showPopover();
    window.clearTimeout(this.timer);
    if (autoHide) this.timer = window.setTimeout(() => this.hide(), autoHide);
  }

  /** Hides the bar only while it still shows `message`: a reader whose failure it said takes it away when that reader succeeds, and leaves
   * the message of another reader's failure (the bar is shared and one message is on it at a time). */
  hideIfShowing(message) {
    if (!this.root.hidden && this.text.textContent === message) this.hide();
  }

  /** Shows `message` unless the bar shows another reader's message: that failure stays until its own reader recovers. */
  showUnlessBusy(message, options) {
    if (this.root.hidden || this.text.textContent === message) this.show(message, options);
  }

  hide() {
    this.action = null;
    window.clearTimeout(this.timer);
    this.#closePopover();
    this.root.hidden = true;
  }

  #closePopover() {
    try {
      if (this.root.matches(":popover-open")) this.root.hidePopover();
    } catch {
      /* no popover support: the bar is in the page */
    }
  }
}
