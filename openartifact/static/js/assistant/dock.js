/* Docked or floating (card 277, ADR-125): the button of the header turns the panel into a window inside the application and back, the
 * title bar is its handle (pointer drag; with the handle focused the arrow keys move it by 16 px, Shift by 64 px). The chat is the same
 * DOM in both modes, only the container's style changes: no remount, so the typed text, the scroll position and the focus stay.
 *
 * State: the attribute `data-assistant-dock="floating"` on <html> plus the variables `--assistant-float-x/-y` (early.js sets them before
 * first paint) and the session storage of the registry (dock-model.js). The CSS also pulls the window back inside the viewport on its own, so a resize needs
 * no script; below 640 px the layout is the whole screen and this file does nothing (the stored place is kept for the way back). */
import { sessionArea } from "../storage.js";
import { canFloat, clampPos, defaultPos, dragPos, keyPos, readDock, readPos, writeDock, writePos } from "./dock-model.js";

const root = document.documentElement;
const panel = document.querySelector("[data-assistant-panel]");
const button = panel?.querySelector("[data-assistant-dock-toggle]");
const handle = panel?.querySelector("[data-assistant-handle]");

const storage = () => sessionArea; // the registry's view of sessionStorage (storage.js): a blocked storage reads as nothing there

const wide = () => canFloat(window.innerWidth);
const isFloating = () => root.dataset.assistantDock === "floating";
const viewport = () => ({ width: root.clientWidth, height: root.clientHeight });
const sizeOf = () => {
  const rect = panel.getBoundingClientRect();
  return { width: rect.width, height: rect.height };
};

function applyPos(pos) {
  root.style.setProperty("--assistant-float-x", `${pos.x}px`);
  root.style.setProperty("--assistant-float-y", `${pos.y}px`);
}

/** Where the window is on screen now (not the stored value: the CSS may have pulled it inside). */
function shownPos() {
  const rect = panel.getBoundingClientRect();
  return { x: rect.left, y: rect.top };
}

/** The name and the state of the button, and a handle that can be reached only while the window floats. */
function render() {
  const floating = isFloating();
  button.setAttribute("aria-pressed", String(floating));
  const label = floating ? button.dataset.labelDock : button.dataset.labelUndock;
  button.setAttribute("aria-label", label);
  button.setAttribute("title", label);
  if (floating && wide()) {
    handle.setAttribute("tabindex", "0");
    handle.setAttribute("aria-label", handle.dataset.label);
  } else {
    handle.removeAttribute("tabindex");
    handle.removeAttribute("aria-label");
  }
}

/** Put the window at `pos` (kept inside) and remember it. */
function place(pos) {
  const clamped = clampPos(pos, sizeOf(), viewport());
  applyPos(clamped);
  writePos(storage(), clamped);
}

function setDock(floating) {
  if (floating === isFloating()) return;
  if (floating) {
    const docked = { left: panel.offsetLeft, top: panel.offsetTop }; // where the panel is (not where a slide has got to): the first place of the window
    root.dataset.assistantDock = "floating";
    place(readPos(storage()) ?? defaultPos(docked, sizeOf(), viewport()));
  } else {
    delete root.dataset.assistantDock;
  }
  writeDock(storage(), floating ? "floating" : "docked");
  render();
}

if (panel && button && handle) {
  if (readDock(storage()) === "floating") root.dataset.assistantDock = "floating"; // the same state early.js applied
  else delete root.dataset.assistantDock;
  render();
  button.addEventListener("click", () => {
    setDock(!isFloating());
    button.focus({ preventScroll: true });
  });
  window.addEventListener("resize", render);

  let drag = null;
  handle.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !isFloating() || !wide()) return;
    drag = { id: event.pointerId, start: shownPos(), from: { x: event.clientX, y: event.clientY } };
    handle.setPointerCapture?.(event.pointerId);
    panel.classList.add("assistant-panel--moving");
    // No handle.focus() here: a script focus counts as keyboard focus (:focus-visible) when nothing had the focus, e.g. after a page change,
    // and drew a ring around the title. The handle has tabindex 0, so the press focuses it natively (without the ring) and the arrow keys work.
    // No text selection while dragging: user-select none (CSS).
  });
  handle.addEventListener("pointermove", (event) => {
    if (!drag || event.pointerId !== drag.id) return;
    applyPos(clampPos(dragPos(drag.start, drag.from, { x: event.clientX, y: event.clientY }), sizeOf(), viewport()));
  });
  const end = (event) => {
    if (!drag || event.pointerId !== drag.id) return;
    drag = null;
    panel.classList.remove("assistant-panel--moving");
    place(shownPos());
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);

  handle.addEventListener("keydown", (event) => {
    if (!isFloating() || !wide() || event.altKey || event.ctrlKey || event.metaKey) return;
    const next = keyPos(shownPos(), event.key, event.shiftKey);
    if (!next) return;
    event.preventDefault();
    place(next);
  });
}
