/* UI wiring of the shell: binds the toggles to the theme and sidebar state (theme.js) and keeps
 * their ARIA in sync. */
import { ActionMenu } from "./components/action-menu.js";
import { chooseLanguage, language, languages, t } from "./i18n.js";
import { request } from "./http.js";
import { runSlot } from "./registry.js";
import { BUILTIN_HEADER_TOOLS, BUILTIN_MODULES, HEADER_TOOLS_SLOT, MODULES_SLOT, checkParts } from "./shell-parts.js";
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

/** The built-in tools of the header (slot openartifact.shell.header-tools; the server draws the buttons, openartifact/ui/regions/shell.py).
 * A tool the layout hides has no button, and every line here tolerates that. `signout` is a plain form: nothing to bind. */
const headerTools = {
  language: () => {
    const languageMenu = new ActionMenu();
    languageButton?.addEventListener("click", () =>
      languageMenu.toggle(
        languageButton,
        languages().map(({ code, name }) => ({ label: name, icon: code === language() ? "check" : "globe", onSelect: () => code !== language() && chooseLanguage(code) })),
        t("header.language_menu"),
      ),
    );
  },
  theme: () => {
    themeButton?.addEventListener("click", Theme.toggle);
    document.addEventListener("themechange", syncTheme);
    syncTheme();
  },
  signout: () => {},
};

/** The modules that run on every page (slot openartifact.shell.modules). They are imported when they run, so a module the layout hides is never
 * loaded. The assistant is five modules that run in this order; hiding it hides its user interface only, its API stays (the pages that
 * register a screen reader import `assistant/ui-context.js` themselves). */
const pageModules = {
  "stop-banner": () => import("./components/stop-banner.js"), // the banner while STOP is on (ADR-076), on every page
  "system-overlay": () => import("./components/system-overlay.js"), // the one window for what the system reports (ADR-106, #295)
  notifications: () => import("./components/notifications.js"), // the short, temporary boxes at the bottom right (ADR-143)
  assistant: async () => {
    await import("./assistant/panel.js"); // the panel next to the navigation (card #273)
    await import("./assistant/chat.js"); // the conversation in its body and footer (card #275)
    await import("./assistant/history.js"); // the list of old conversations (card #274)
    await import("./assistant/dock.js"); // docked or floating window (card #277)
    await import("./assistant/ui-context.js"); // the screen, told to the assistant only when it asks (card #289)
  },
};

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
document.addEventListener("sidebarchange", syncSidebar);
syncSidebar();

// what other distributions add to the header and to every page runs next to the built-in parts (ADR-131, addendum 24)
const facade = { t, request };
runSlot(HEADER_TOOLS_SLOT, { builtins: checkParts(HEADER_TOOLS_SLOT, headerTools, BUILTIN_HEADER_TOOLS), ctx: facade });
runSlot(MODULES_SLOT, { builtins: checkParts(MODULES_SLOT, pageModules, BUILTIN_MODULES), ctx: facade });
