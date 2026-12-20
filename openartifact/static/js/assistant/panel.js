/* The assistant panel of the shell (card #273, ADR-125): opens and closes the overlay next to the main navigation and keeps it open from page
 * to page. Loaded by main.js, so every page with the navigation has it. The conversation (chat.js, card #275) and its lifecycle (#274) fill the
 * body and the footer slots; they listen to `assistantpanelchange` on `document` (detail: `{ open }`) and to `assistantconfigured`
 * (detail: `{ configured }`, after each check of the options).
 *
 * The open state is the attribute `data-assistant="open"` of <html> (set before first paint by early.js, so the CSS needs no script) and
 * the session storage of the registry (this tab only; closing does not delete anything). */
import { request } from "../http.js";
import { sessionArea } from "../storage.js";
import { notConfigured, readOpen, visibleBox, writeOpen } from "./panel-model.js";

const root = document.documentElement;
const panel = document.querySelector("[data-assistant-panel]");
const toggle = document.querySelector("[data-panel-toggle='assistant']");

/** The slots the later cards fill. */
export const slots = {
  body: panel?.querySelector("[data-assistant-body]") ?? null,
  footer: panel?.querySelector("[data-assistant-footer]") ?? null,
};

const isOpen = () => root.dataset.assistant === "open";
let checked = 0;

/** Whether the assistant can answer; the notice shows only when the options say it cannot. A failed read leaves the panel quiet. */
async function showNotice() {
  const notice = panel.querySelector("[data-assistant-notice]");
  const mine = ++checked;
  let options = null;
  try {
    options = await request("/api/settings/assistant/options");
  } catch {
    options = null;
  }
  if (mine !== checked) return;
  const missing = notConfigured(options);
  notice.hidden = !missing;
  if (Number(options?.message_max) > 0) panel.dataset.messageMax = String(options.message_max); // the chat's limit, from the server (card #429)
  panel.dataset.configured = missing ? "no" : "yes"; // the chat reads this at its start and hears the event after it
  document.dispatchEvent(new CustomEvent("assistantconfigured", { detail: { configured: !missing } }));
}

function render(open) {
  if (open) root.dataset.assistant = "open";
  else delete root.dataset.assistant;
  toggle?.setAttribute("aria-expanded", String(open));
  if (open) showNotice();
}

/** Open or close it as the user asks: remember it for the tab, move the focus (into the panel, back to the entry), tell the others. */
export function setOpen(open) {
  if (!panel || open === isOpen()) return;
  render(open);
  writeOpen(sessionArea, open);
  if (open) {
    void panel.offsetWidth; // the panel is visible only after the style is applied, and only a visible element takes the focus
    panel.focus({ preventScroll: true });
  }
  else if (panel.contains(document.activeElement) || document.activeElement === document.body) toggle?.focus();
  document.dispatchEvent(new CustomEvent("assistantpanelchange", { detail: { open } }));
}

/** On a phone the on-screen keyboard shrinks the visible area, not the layout: the panel takes the visible box (CSS variables set through
 * the style object, which the CSP allows), so the input stays above the keyboard. Without the keyboard they are gone (100dvh). */
function followKeyboard() {
  const box = visibleBox(window.visualViewport, window.innerHeight);
  if (box) {
    panel.style.setProperty("--assistant-vv-height", `${box.height}px`);
    panel.style.setProperty("--assistant-vv-top", `${box.top}px`);
  } else {
    panel.style.removeProperty("--assistant-vv-height");
    panel.style.removeProperty("--assistant-vv-top");
  }
}

if (panel && toggle) {
  window.visualViewport?.addEventListener("resize", followKeyboard);
  window.visualViewport?.addEventListener("scroll", followKeyboard);
  render(readOpen(sessionArea)); // the same state early.js applied; this adds the notice
  toggle.addEventListener("click", () => setOpen(!isOpen()));
  panel.querySelector("[data-assistant-close]").addEventListener("click", () => setOpen(false));
  panel.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !event.defaultPrevented) setOpen(false);
  });
  panel.dataset.ready = "true"; // the entry answers from here on (a test waits for it)
  // The slide is only for a change the user makes: a page that loads with the panel open shows it in place.
  requestAnimationFrame(() => requestAnimationFrame(() => panel.classList.add("is-animated")));
}
