/* UI wiring of the shell: binds the toggles to the theme and sidebar state (theme.js) and keeps
 * their ARIA in sync. */
import { ActionMenu } from "./components/action-menu.js";
import "./components/stop-banner.js"; // the banner while STOP is on (ADR-076), on every page
import "./components/uncontrolled-overlay.js"; // the overlay for executions the system ended (ADR-106), on every page
import "./components/findings-overlay.js"; // the window for what the start found (card #295), information only, on every page
import "./assistant/panel.js"; // the assistant panel next to the navigation (card #273), on every page
import "./assistant/chat.js"; // the conversation in its body and footer (card #275)
import "./assistant/history.js"; // the list of old conversations (card #274)
import "./assistant/dock.js"; // docked or floating window (card #277)
import "./assistant/ui-context.js"; // the screen, told to the assistant only when it asks (card #289)
import { chooseLanguage, language, languages, t } from "./i18n.js";
import { KEYS, readJson } from "./storage.js";

const { Theme, Sidebar } = window.OpenArtifact;
const themeButton = document.querySelector("[data-theme-toggle]");
const sidebarButton = document.querySelector("[data-sidebar-toggle]");

function syncTheme() {
  if (!themeButton) return;
  const dark = Theme.current() === "dark";
  themeButton.setAttribute("aria-pressed", String(dark));
  themeButton.setAttribute("aria-label", dark ? t("main.switch_light_mode") : t("main.switch_dark_mode"));
}

function syncSidebar() {
  if (!sidebarButton) return;
  const expanded = Sidebar.current() !== "collapsed";
  sidebarButton.setAttribute("aria-expanded", String(expanded));
  sidebarButton.setAttribute("aria-label", expanded ? t("sidebar.collapse_sidebar") : t("main.expand_sidebar"));
}

const languageButton = document.querySelector("[data-language-toggle]");
const languageMenu = new ActionMenu();
languageButton?.addEventListener("click", () =>
  languageMenu.toggle(
    languageButton,
    languages().map(({ code, name }) => ({ label: name, icon: code === language() ? "check" : "globe", onSelect: () => code !== language() && chooseLanguage(code) })),
    t("header.language_menu"),
  ),
);
themeButton?.addEventListener("click", Theme.toggle);
sidebarButton?.addEventListener("click", Sidebar.toggle);
// Narrow: the expanded sidebar is an overlay, so tapping outside it (or Escape) closes it.
document.addEventListener("pointerdown", (event) => {
  if (Sidebar.isNarrow() && !event.target.closest("#sidebar")) Sidebar.collapseIfNarrow();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") Sidebar.collapseIfNarrow();
});

// "Pipeline" reopens the pipeline (and the action) the user was last working on; the editor writes this.
const last = readJson(KEYS.lastPipeline);
if (last?.slug && window.location.pathname !== "/pipelines") {
  const href = `/pipelines/${encodeURIComponent(last.slug)}${last.node ? `?select=${encodeURIComponent(last.node)}` : ""}`;
  document.querySelectorAll('.sidebar a[href="/pipelines"]').forEach((a) => a.setAttribute("href", href));
}
document.addEventListener("themechange", syncTheme);
document.addEventListener("sidebarchange", syncSidebar);
syncTheme();
syncSidebar();
