/* The notifications of every page: small boxes at the bottom right, stacked, that stay for a while and fade out. They come from the
 * event `notification.sent` of the event stream the page shares (tasks/events.js: no second connection); nothing is stored, so a page
 * that is not open when one is sent never shows it and a reload does not bring it back (ADR-143).
 *
 * A box has its type's colour AND its own symbol (and the type as a word for a screen reader), the text (always set as text, never as
 * markup) and a close button; with a link the whole box opens it (the link stretches over the box, the button stays on top). An error is
 * announced at once (`role="alert"`), the others politely (`role="status"`). The pointer or the keyboard on a box pauses its time; Escape
 * closes the focused box and gives the focus back to where it came from; with reduced motion a box goes at once instead of fading. The
 * stack stands in the top layer (a popover), so an open window does not cover it, and takes no pointer events beside the boxes.
 *
 * The numbers (how long a type stays, how many stand) are the personal settings. They are read when the first notification arrives (a page
 * that never gets one makes no request for them) and follow `settings.changed` without a reload. What stands and for how long is decided
 * by notification-model.js; this file draws it. */
import { request } from "../http.js";
import { t, plural } from "../i18n.js";
import { connectEvents } from "../tasks/events.js";
import { icon } from "./icons.js";
import { NotificationStack, fromEvent, iconOf, leaveDelay, settingsOf } from "./notification-model.js";

const SETTINGS_URL = "/api/settings/personal";
const reduced = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
const clock = () => performance.now();

/** Start the notifications on this page: the host element, the stack and the listener of the stream. Returns what a test needs. */
export function mountNotifications(doc = document) {
  const host = doc.createElement("div");
  host.className = "notifications";
  host.dataset.notifications = "";
  host.setAttribute("role", "region");
  host.setAttribute("aria-label", t("notifications.region"));
  host.setAttribute("popover", "manual");
  host.hidden = true;
  const list = doc.createElement("div");
  list.className = "notifications__list";
  const more = doc.createElement("div");
  more.className = "notice-more";
  more.dataset.noticeMore = "";
  more.hidden = true;
  host.append(list, more);
  doc.body.append(host);

  const stack = new NotificationStack(settingsOf(null));
  const elements = new Map();
  let timer = null;
  let settingsRead = null;
  /** Where the focus was before it went into a box: Escape and the close button give it back. */
  let returnTo = null;

  const popover = (open) => {
    try {
      if (open && !host.matches(":popover-open")) host.showPopover();
      if (!open && host.matches(":popover-open")) host.hidePopover();
    } catch {
      /* no popover support: the host is fixed in the page (css) */
    }
  };

  function leave(id, element) {
    elements.delete(id);
    const hadFocus = element.contains(doc.activeElement);
    const delay = leaveDelay(reduced());
    if (hadFocus && returnTo?.isConnected) returnTo.focus();
    if (!delay) return element.remove();
    element.classList.add("is-leaving");
    element.setAttribute("aria-hidden", "true");
    setTimeout(() => element.remove(), delay);
  }

  function build(box) {
    const element = doc.createElement("div");
    element.className = `notice notice--${box.type}`;
    element.dataset.notice = "";
    element.dataset.type = box.type;
    element.setAttribute("role", box.type === "error" ? "alert" : "status");
    element.setAttribute("aria-live", box.type === "error" ? "assertive" : "polite");
    const symbol = doc.createElement("span");
    symbol.className = "notice__icon";
    symbol.setAttribute("aria-hidden", "true");
    symbol.append(icon(iconOf(box.type)));
    const body = doc.createElement("div");
    body.className = "notice__body";
    const kind = doc.createElement("span");
    kind.className = "visually-hidden";
    kind.textContent = `${t(`notifications.type.${box.type}`)}: `;
    const text = doc.createElement(box.link ? "a" : "span");
    text.className = "notice__text";
    text.dataset.noticeText = "";
    text.textContent = box.text;
    if (box.link) {
      text.href = box.link;
      text.classList.add("notice__link");
      text.addEventListener("click", () => close(box.id));
    }
    body.append(kind, text);
    const closeButton = doc.createElement("button");
    closeButton.type = "button";
    closeButton.className = "icon-button icon-button--xs icon-button--quiet notice__close";
    closeButton.dataset.noticeClose = "";
    closeButton.setAttribute("aria-label", t("notifications.close"));
    closeButton.append(icon("x"));
    closeButton.addEventListener("click", () => close(box.id));
    element.append(symbol, body, closeButton);
    // the time of a box stops while the pointer or the keyboard is on it
    const on = { pointer: false, focus: false };
    const sync = () => (on.pointer || on.focus ? stack.pause(box.id, clock()) : stack.resume(box.id, clock())) && schedule();
    element.addEventListener("pointerenter", () => ((on.pointer = true), sync()));
    element.addEventListener("pointerleave", () => ((on.pointer = false), sync()));
    element.addEventListener("focusin", (event) => {
      if (!element.contains(event.relatedTarget)) returnTo = event.relatedTarget;
      on.focus = true;
      sync();
    });
    element.addEventListener("focusout", (event) => {
      if (element.contains(event.relatedTarget)) return;
      on.focus = false;
      sync();
    });
    element.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation(); // it closes this box, not the window behind it
      close(box.id);
    });
    return element;
  }

  function render() {
    const standing = stack.visible();
    const ids = new Set(standing.map((box) => box.id));
    for (const [id, element] of [...elements]) if (!ids.has(id)) leave(id, element);
    for (const box of standing) {
      if (elements.has(box.id)) continue;
      const element = build(box);
      elements.set(box.id, element);
      list.append(element);
    }
    const waiting = stack.more();
    more.hidden = waiting === 0;
    more.textContent = waiting ? plural("notifications.more", waiting) : "";
    const any = standing.length > 0 || list.childElementCount > 0;
    host.hidden = !any;
    popover(any);
    schedule();
  }

  function schedule() {
    clearTimeout(timer);
    timer = null;
    const next = stack.nextExpiry();
    if (next === null) return;
    timer = setTimeout(() => {
      stack.tick(clock());
      render();
    }, Math.max(0, next - clock()));
  }

  function close(id) {
    if (stack.close(id, clock())) render();
  }

  // the host hides when the last box has faded out
  const emptied = new MutationObserver(() => {
    if (!list.childElementCount && !stack.visible().length) {
      host.hidden = true;
      popover(false);
    }
  });
  emptied.observe(list, { childList: true });

  async function readSettings() {
    try {
      stack.setSettings(settingsOf(await request(SETTINGS_URL)), clock());
    } catch {
      /* the page's own numbers stay */
    }
  }

  async function receive(data) {
    const box = fromEvent(data, t);
    if (!box) return;
    settingsRead ??= readSettings();
    await settingsRead;
    stack.add(box, clock());
    render();
  }

  const disconnect = connectEvents({
    onEvent: (type, data) => {
      if (type === "notification.sent") receive(data);
      if (type === "settings.changed" && data.personal) {
        settingsRead = Promise.resolve();
        stack.setSettings(settingsOf(data.personal), clock());
        render();
      }
    },
    onOpen: () => {
      host.dataset.open = ""; // the stream is open: what is sent from now on arrives here
      settingsRead = null; // events may have been missed: the numbers are read again with the next notification
    },
    onClosed: () => {},
  });
  return { host, stack, receive, disconnect };
}

if (typeof document !== "undefined" && document.body) mountNotifications();
