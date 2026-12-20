/* Settings > Personal (ADR-062): the form is the manifest `ui/forms/personal.yaml`, drawn by components/form-view.js. A switch
 * is saved when it is changed (persist policy of the catalog), one request at a time; a number is saved when the typing has
 * paused (NUMBER_PAUSE_MS), so a value typed digit by digit is sent once.
 * A form is never drawn under a person who is in it (personal-model.js `mayDraw`): what arrives unasked (another tab's
 * `settings.changed`, the event of this page's own save, a re-read after a reconnect, the storage status) is held while a typed number
 * waits for its pause, while a save is on its way, and while the window has the focus and the focus is in the form; the form is drawn
 * with what the server holds when none of that is true any more (the focus leaves it, the window loses the focus, the save is over). A form
 * the person is not in takes it at once. The answer to the person's own action is drawn at once, unless a typed number waits. */
import { AlertBar } from "../components/alert-bar.js";
import { FormView } from "../components/form-view.js";
import { request } from "../http.js";
import { t } from "../i18n.js";
import { connectEvents } from "../tasks/events.js";
import { Tabs } from "../components/tabs.js";
import { runSlot } from "../registry.js";
import { panelFactories, TABS_SLOT } from "./personal-panels.js";
import { BUILTIN_SECTIONS, SECTIONS_SLOT } from "./personal-tabs.js";
import { clearableKeys, contextChanged, fieldKeys, isSendable, mayDraw } from "./personal-model.js";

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
/** The forms that wait for a draw with the context they hold (`stale`), and those that wait for a draw with the values the server holds
 * (`staleValues`, `saved`). `reread`: what is held came unasked, so the server is asked again when it may be drawn (an event can be older
 * than the answer of a save, and it carries no order). */
const stale = new Set();
const staleValues = new Set();
let reread = false;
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
/** The one reading of the storage status: the Storage panel (when the layout has it) and the forms take it from here. A status that cannot be read
 * is said in the banner with its retry, whether or not there is a panel: without it the forms would show the manifest's limits unnoticed. */
let storageFailed = false;
const showStorageFailure = () => banner.showUnlessBusy(t("settings.personal_page.storage_could_not_be"), { retry: true }); // another reader's failure stays; its retry reads this too
let storageRead = false; // the Storage tab was shown: what is read again on an event is only what was read before
async function readStorage() {
  storageRead = true;
  try {
    const status = await request("/api/settings/storage");
    takeStorageStatus(status);
    banner.hideIfShowing(t("settings.personal_page.storage_could_not_be")); // another reader's message stays
    storageFailed = false;
    return status;
  } catch (problem) {
    storageFailed = true;
    showStorageFailure();
    throw problem;
  }
}
/** The status again after an event (a setting of the storage or of the run limits, a cleaning): the page's reader serves the panel and the forms,
 * whether or not the layout has the panel. Nothing is read for a tab that was never shown. */
function refreshStorage() {
  if (storageRead) (panels.storage ? panels.storage.refresh() : readStorage()).catch(() => {});
}
function focusInside(host, next) {
  return document.hasFocus() && next instanceof Element && host.contains(next);
}

/** Whether a form may be drawn now (`unasked`: what arrives without the person asking; `queued`: saves that wait behind the answer being
 * drawn). `next` is the focus, or where it is going: a form drawn while the focus moves inside it loses the click on a switch and the
 * control a Tab reaches. */
function mayDrawNow(form, { unasked, queued = 0 }, next = document.activeElement) {
  return mayDraw({ waiting: timers.size > 0 || queued > 0, saving: saving > 0, unasked, focusInside: focusInside(form.host, next) });
}

/** Draws the forms that wait once they may be drawn. A form that waits for the server's values is drawn by the answer of a new read when
 * what it holds came unasked. */
function settle(next = document.activeElement) {
  const ready = [...new Set([...stale, ...staleValues])].filter((each) => mayDrawNow(each, { unasked: true }, next));
  const again = reread && ready.some((each) => staleValues.has(each));
  if (again) reread = false;
  for (const each of ready) {
    if (again && staleValues.has(each)) continue; // the answer of the read draws it
    if (staleValues.has(each)) each.values = { ...saved };
    stale.delete(each);
    staleValues.delete(each);
    each.render();
  }
  if (again) load();
}
/** The panels of the tabs: the built-in ones are built here, the ones other distributions add by their modules (registry.js). */
const panels = {};
const facade = { root, tabs, banner, request, t, panel: (key) => document.getElementById(`st-panel-${key}`) };
await runSlot(TABS_SLOT, { builtins: panelFactories({ banner, tabs, fromHash, panels, readStorage }), ctx: facade });
/** The blocks inside a tab: the built-in ones are drawn and built with their tab, the ones other distributions add run their modules here. */
await runSlot(SECTIONS_SLOT, { builtins: Object.fromEntries(BUILTIN_SECTIONS.map((key) => [key, () => undefined])), ctx: facade });
const { limits, assistant, handbook, runtimes } = panels;

function showError(message) {
  errorLine.textContent = message;
  errorLine.hidden = !message;
}

/** The values the forms show: what the server holds. `unasked`: it arrived without the person asking (an event, a read after a
 * reconnect): while a save is on its way or a number waits, the forms keep what they show and the server is asked again when they may be
 * drawn. `answer`: it is the answer of the save being sent (`send`): the saves queued behind it are newer. A form that may not be drawn
 * now is drawn by `settle` with what is in `saved` then. */
function show(settings, { unasked = false, answer = false } = {}) {
  if (unasked && (saving || timers.size)) {
    for (const each of forms) staleValues.add(each);
    reread = true;
    return;
  }
  saved = { ...settings };
  const held = reread; // an event came inside a save: this answer may be older
  for (const each of forms) {
    if (mayDrawNow(each, { unasked, queued: answer ? saving - 1 : 0 })) {
      each.values = { ...settings };
      stale.delete(each);
      if (!held) staleValues.delete(each);
      each.render();
    } else {
      staleValues.add(each);
      if (unasked) reread = true; // the person is in the form: what is held may be older than the server's
    }
  }
}

function build(manifest, settings) {
  saved = { ...settings };
  forms = [];
  stale.clear();
  staleValues.clear();
  reread = false;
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

async function load({ answer = false } = {}) {
  try {
    // the storage status is not asked here: the General form needs none of it, and the Storage tab reads it when it is shown
    const [settings, manifest] = await Promise.all([request(URL), forms.length ? null : request("/api/forms/personal")]);
    if (!forms.length) build(manifest, settings);
    else show(settings, { unasked: !answer, answer });
    banner.hideIfShowing(t("settings.personal_page.personal_could_not_be")); // only its own message: another reader's failure stays
    if (storageFailed) showStorageFailure(); // its message may have been replaced by this reader's: it is still unread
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
    else show(result, { answer: true });
    status.textContent = t("settings.personal_page.saved");
    if (key.startsWith("storage_")) refreshStorage(); // the warning and the cleaner's interval follow the setting
  } catch (problem) {
    status.textContent = "";
    showError(Object.values(problem.fieldErrors ?? {})[0] ?? problem.detail ?? problem.message);
    await load({ answer: true }); // the form shows what the server holds again
  } finally {
    saving -= 1;
    settle();
  }
}
root.addEventListener("focusout", (event) => settle(event.relatedTarget)); // a person leaves a form: it takes what waited
window.addEventListener("blur", () => settle()); // a tab in the background is up to date when the person comes back to it

banner.onRetry(() => {
  if (storageFailed) refreshStorage();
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
    if (type === "settings.changed" && data.personal) show(data.personal, { unasked: true });
    if (type === "settings.changed" && data.run_limits) {
      limits?.show(data.run_limits); // another tab saved them
      if (forms.length && !saving) refreshStorage(); // the default and the most of a stored output follow the size of a value (card #632)
    }
    if (type === "settings.changed" && data.runtimes) runtimes?.show(data.runtimes); // an install in this or another tab
    if (type === "settings.changed" && data.assistant) assistant?.show(data.assistant); // another tab saved it
    if (type === "storage.cleaned") refreshStorage(); // a pass of the background cleaner
  },
});
