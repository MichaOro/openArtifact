/* Settings > Personal (ADR-062): the form is the manifest `ui/forms/personal.yaml`, drawn by components/form-view.js. A switch
 * is saved when it is changed (persist policy of the catalog), one request at a time; a number is saved when the typing has
 * paused (NUMBER_PAUSE_MS), so a value typed digit by digit is sent once, and the form is not drawn again over a field the
 * user is typing in. Another tab's change arrives as `settings.changed` and is shown unless a save of this one is still on its way. */
import { AlertBar } from "../components/alert-bar.js";
import { FormView } from "../components/form-view.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { connectEvents } from "../tasks/events.js";
import { Tabs } from "../components/tabs.js";
import { runSlot } from "../registry.js";
import { panelFactories, TABS_SLOT } from "./personal-panels.js";
import { BUILTIN_SECTIONS, SECTIONS_SLOT } from "./personal-tabs.js";
import { clearableKeys, contextChanged, fieldKeys, isSendable } from "./personal-model.js";

const URL = "/api/settings/personal";
const root = document.querySelector("[data-personal-settings]");
const status = root.querySelector("[data-status]");
const errorLine = root.querySelector("[data-form-error]");
const banner = new AlertBar();
const NUMBER_PAUSE_MS = 700;
/** `#database` was a tab of its own once: a link to it opens the storage tab, where the database now is. */
const fromHash = () => {
  const name = location.hash.slice(1) === "database" ? "storage" : location.hash.slice(1);
  return [...document.querySelectorAll("[data-st-tabs] [data-tab]")].some((tab) => tab.dataset.tab === name) ? name : "general";
};
/** The tab is in the address: a reload and a link open the same one. */
const tabs = new Tabs(document.querySelector("[data-st-tabs]"), (name) => history.replaceState(null, "", `#${name}`));
tabs.select(fromHash(), { notify: false });
window.addEventListener("hashchange", () => tabs.select(fromHash(), { notify: false }));
/** One form per tab of the page: the manifest names the tab of each section; the values are shared. */
let forms = [];
/** The keys that may be emptied (a manifest default of null): an emptied weight is not sent, it would only be refused. The manifest API
 * leaves a null default out (exclude_none), so "no default" is `undefined` here as well as `null`. */
let clearable = new Set();
let context = {};
let saved = {};
let saving = 0;
const timers = new Map();
/** The keys each form draws, and the forms that wait for a redraw (a new context arrived while a person was in them). */
const keysOf = new Map();
const stale = new Set();
/** What the Storage tab read (the defaults and the most of a limit): a form takes it when it arrives, and a form built later takes it at once.
 * A form is drawn again only when what it draws changed, and not under a person who is typing in it or whose number is waiting to be saved:
 * it has the new context at once (the next drawing uses it) and is drawn when that is over (`settle`). */
function takeStorageStatus(status) {
  const before = context;
  context = { defaults: status.defaults ?? {}, maxima: status.maxima ?? {}, on_values: status.on_values ?? {} };
  for (const each of forms) {
    each.context = context;
    if (contextChanged(before, context, keysOf.get(each))) stale.add(each);
  }
  settle();
}
/** Draws the forms that wait, unless a person is typing in one (`next`: the element that has the focus, or is about to) or a save is waiting. */
function settle(next = document.activeElement) {
  const typing = (host) => next instanceof HTMLInputElement && host.contains(next);
  for (const each of stale) {
    if (saving || timers.size || typing(each.host)) continue;
    stale.delete(each);
    each.render();
  }
}
/** The panels of the tabs: the built-in ones are built here, the ones other distributions add by their modules (registry.js). */
const panels = {};
const facade = { root, tabs, banner, request, t, panel: (key) => document.getElementById(`st-panel-${key}`) };
await runSlot(TABS_SLOT, { builtins: panelFactories({ banner, tabs, fromHash, panels, onStorageStatus: takeStorageStatus }), ctx: facade });
/** The blocks inside a tab: the built-in ones are drawn and built with their tab, the ones other distributions add run their modules here. */
await runSlot(SECTIONS_SLOT, { builtins: Object.fromEntries(BUILTIN_SECTIONS.map((key) => [key, () => undefined])), ctx: facade });
const { storage, limits, assistant, handbook, runtimes } = panels;

function showError(message) {
  errorLine.textContent = message;
  errorLine.hidden = !message;
}

/** The values the forms show: what the server holds. */
function show(settings) {
  saved = { ...settings };
  stale.clear(); // drawn now, with the context the forms hold
  for (const each of forms) {
    each.values = { ...settings };
    each.render();
  }
}

function build(manifest, settings) {
  saved = { ...settings };
  forms = [];
  stale.clear();
  keysOf.clear();
  clearable = clearableKeys(manifest);
  for (const name of ["general", "storage"]) {
    const sections = manifest.sections.filter((section) => (section.tab ?? "general") === name);
    const host = root.querySelector(`[data-form="${name}"]`);
    if (!host) continue; // its tab is hidden by the installation
    const form = new FormView(host, { manifest: { ...manifest, sections }, values: { ...settings }, context, onChange: (values, key) => schedule(key, values[key]) });
    keysOf.set(form, fieldKeys({ sections }));
    forms.push(form);
  }
}

async function load() {
  try {
    // the storage status is not asked here: the General form needs none of it, and the Storage tab reads it when it is shown
    const [settings, manifest] = await Promise.all([request(URL), forms.length ? null : request("/api/forms/personal")]);
    if (!forms.length) build(manifest, settings);
    else show(settings);
    banner.hide();
  } catch {
    banner.show(t("settings.personal_page.personal_could_not_be"), { retry: true });
  }
}

/** A switch is saved at once; a number once the typing has paused. */
function schedule(key, value) {
  clearTimeout(timers.get(key));
  timers.delete(key);
  if (typeof value === "boolean") return persist(key, value);
  if (!isSendable(key, value, clearable)) return; // a field with a default is not cleared by emptying it: the last number stays
  // a limit that is switched on or off or reset gains or loses its number: saved at once, and the widget has drawn itself already
  if ((value === null) !== (saved[key] === null || saved[key] === undefined)) return persist(key, value, true);
  status.textContent = "";
  timers.set(
    key,
    setTimeout(() => {
      timers.delete(key);
      persist(key, value, true);
    }, NUMBER_PAUSE_MS),
  );
}

let queue = Promise.resolve();
/** One request at a time, in the order the user made the changes. */
function persist(key, value, typing = false) {
  saving += 1;
  queue = queue.then(() => send(key, value, typing));
  return queue;
}

async function send(key, value, typing) {
  status.textContent = t("editor.setting_controls.saving");
  showError("");
  try {
    const result = await request(URL, { method: "PUT", body: JSON.stringify({ [key]: value }) });
    if (typing && result[key] === value) saved = { ...result }; // what the user typed is what the server holds: no redraw
    else show(result);
    status.textContent = t("settings.personal_page.saved");
    if (key.startsWith("storage_")) storage?.refreshIfLoaded(); // the warning and the cleaner's interval follow the setting
  } catch (problem) {
    status.textContent = "";
    showError(Object.values(problem.fieldErrors ?? {})[0] ?? problem.detail ?? problem.message);
    await load(); // the form shows what the server holds again
  } finally {
    saving -= 1;
    settle();
  }
}
root.addEventListener("focusout", (event) => settle(event.relatedTarget)); // a person leaves a form: it takes what waited

banner.onRetry(() => {
  load();
  limits?.reloadIfAsked();
  assistant?.reloadIfAsked();
  handbook?.reloadIfAsked();
});
load();

/** The first open of the stream: a tab's data is read when it is shown, so a panel is read again only after a reconnect (the stream was open once). */
let streamOpened = false;
connectEvents({
  onClosed: () => {},
  onOpen: () => {
    const reconnected = streamOpened;
    streamOpened = true;
    if (forms.length) {
      load();
      runtimes?.refresh();
    }
    if (!reconnected) return;
    limits?.reloadIfAsked();
    assistant?.reloadIfAsked();
    handbook?.reloadIfAsked();
  }, // a reconnect: events may have been missed
  onEvent: (type, data) => {
    if (type === "settings.changed" && data.personal && !saving) show(data.personal);
    if (type === "settings.changed" && data.run_limits) {
      limits?.show(data.run_limits); // another tab saved them
      if (forms.length && !saving) storage?.refreshIfLoaded(); // the default and the most of a stored output follow the size of a value (card #632)
    }
    if (type === "settings.changed" && data.runtimes) runtimes?.show(data.runtimes); // an install in this or another tab
    if (type === "settings.changed" && data.assistant) assistant?.show(data.assistant); // another tab saved it
    if (type === "storage.cleaned") storage?.refreshIfLoaded(); // a pass of the background cleaner
  },
});
