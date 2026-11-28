/* A trigger button and a small panel that opens under it and fades in and out (ADR-091 addendum 5): any content that belongs together but
 * should not take room until it is wanted, for example the filters of a list. The panel stays where it is written in the page (it is
 * positioned in the `.popover-anchor` around the button and the panel, so it keeps working inside a form: its inputs still belong
 * to the form and its change events still reach it). A click elsewhere and Escape close it and give the focus back to the button.
 *
 *   <span class="popover-anchor"><button data-toggle aria-haspopup="dialog">...</button><div class="popover-panel" data-panel hidden>...</div></span>
 *   const panel = new PopoverPanel({ trigger: button, panel: element });
 *
 * Behaviour only; the look is `.popover-panel` (components.css). */

const FADE_MS = 140;

export class PopoverPanel {
  /**
   * @param {{trigger: HTMLElement, panel: HTMLElement, onOpen?: () => void, onClose?: () => void}} options
   */
  constructor({ trigger, panel, onOpen = () => {}, onClose = () => {} }) {
    this.trigger = trigger;
    this.panel = panel;
    this.onOpen = onOpen;
    this.onClose = onClose;
    this.timer = null;
    this.opened = false;
    panel.setAttribute("role", "dialog");
    if (!panel.getAttribute("aria-label") && trigger.getAttribute("aria-label")) panel.setAttribute("aria-label", trigger.getAttribute("aria-label"));
    if (!panel.id) panel.id = `popover-panel-${Math.random().toString(36).slice(2, 8)}`;
    trigger.setAttribute("aria-controls", panel.id);
    trigger.setAttribute("aria-expanded", "false");
    trigger.addEventListener("click", () => this.toggle());
    // Escape closes it wherever the focus is (after a click in the panel the focus may be on the page)
    document.addEventListener(
      "keydown",
      (event) => {
        if (event.key === "Escape" && this.opened) {
          event.stopPropagation();
          this.close();
        }
      },
      true,
    );
    document.addEventListener(
      "pointerdown",
      (event) => {
        if (this.isOpen && !panel.contains(event.target) && !trigger.contains(event.target)) this.close({ restoreFocus: false });
      },
      true,
    );
  }

  get isOpen() {
    return this.opened;
  }

  toggle() {
    if (this.isOpen) this.close();
    else this.open();
  }

  open() {
    window.clearTimeout(this.timer);
    this.opened = true;
    this.panel.hidden = false;
    // the class is added one frame later so the fade starts from the hidden state
    window.requestAnimationFrame(() => this.panel.classList.add("is-open"));
    this.trigger.setAttribute("aria-expanded", "true");
    this.onOpen();
  }

  close({ restoreFocus = true } = {}) {
    if (!this.opened) return;
    this.opened = false;
    this.panel.classList.remove("is-open");
    this.trigger.setAttribute("aria-expanded", "false");
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => {
      this.panel.hidden = true;
    }, FADE_MS);
    if (restoreFocus && this.trigger.isConnected) this.trigger.focus({ preventScroll: true });
    this.onClose();
  }
}
