/* The assistant at start, small: the window's dock (dock.js) and the button of the header. The panel, the conversation and the rest are a
 * chunk (chunk.js) that loads when the panel is opened or on intent at the button (hover, focus, press), and at start only when the panel
 * was left open in this tab. Until the chunk is there this module opens and closes the panel itself, with the same state as panel.js
 * (data-assistant on <html>, the session storage), so a click is never lost. */
import "./dock.js";
import { sessionArea } from "../storage.js";
import { load, loadWithAlert, state, watchIntent } from "../loading/lazy.js";
import { readOpen, writeOpen } from "./panel-model.js";

const root = document.documentElement;
const panel = document.querySelector("[data-assistant-panel]");
const toggle = document.querySelector("[data-panel-toggle='assistant']");

const isOpen = () => root.dataset.assistant === "open";
const ready = () => state("assistant") === "loaded"; // from then on panel.js owns the button, the close button and Escape

function setOpen(open) {
  if (open === isOpen()) return;
  if (open) root.dataset.assistant = "open";
  else delete root.dataset.assistant;
  toggle.setAttribute("aria-expanded", String(open));
  writeOpen(sessionArea, open);
  if (open) {
    void loadWithAlert("assistant", () => {
      if (!isOpen()) return;
      panel.focus({ preventScroll: true });
      document.dispatchEvent(new CustomEvent("assistantpanelchange", { detail: { open: true } })); // the conversation starts its polling
    });
  } else if (panel.contains(document.activeElement) || document.activeElement === document.body) toggle.focus();
}

if (panel && toggle) {
  toggle.addEventListener("click", () => {
    if (!ready()) setOpen(!isOpen());
  });
  panel.querySelector("[data-assistant-close]")?.addEventListener("click", () => {
    if (!ready()) setOpen(false);
  });
  panel.addEventListener("keydown", (event) => {
    if (!ready() && event.key === "Escape" && !event.defaultPrevented) setOpen(false);
  });
  watchIntent(toggle, "assistant");
  if (readOpen(sessionArea)) void load("assistant").catch(() => loadWithAlert("assistant")); // left open in this tab: it is there at once
}
