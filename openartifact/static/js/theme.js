/* Central theme + sidebar state manager, and the registry of everything the page keeps in the browser's storage (ADR-194): every key is
 * declared here with a class, `pref` (localStorage, a preference that survives a sign-out) or `session` (sessionStorage, what the person
 * made or named; wiped on a sign-out, a 401 and the login page). The other scripts reach storage only through `window.OpenArtifact.storage`
 * (classic scripts) or storage.js (modules); a key that is not declared is refused, and tests/js/storage-scan.test.mjs fails on one that
 * is written in a source. It is a classic script loaded synchronously in <head> so that the correct state is applied before first paint,
 * and so that a page restored from the back/forward cache is hidden before anything of it can be seen. */
(function () {
  "use strict";

  var root = document.documentElement;
  var KEYS = {
    theme: "openartifact-theme",
    sidebar: "openartifact-sidebar",
    cardNav: "openartifact-card-nav",
    answerRail: "openartifact-answer-rail", // the rail of the window that answers a question (tasks/answer-window.js)
    nodeClipboard: "oa-node-clipboard", // what Ctrl+C copied in a graph editor (editor/clipboard.js): session
    lastPipeline: "oa-last-pipeline", // the pipeline (and action) last worked on; read by main.js: session
    boardGroups: "oa-board-groups", // the open accordions of the grouped board view (tasks/board.js): session
    navSection: "oa-nav-section", // whether the last page was inside the nav group
    assistantOpen: "oa.assistant.open", // whether the assistant panel is open in this tab (assistant/panel-model.js, early.js)
    assistantDock: "oa.assistant.dock", // "docked" | "floating" (assistant/dock-model.js, early.js)
    assistantPos: "oa.assistant.pos", // the corner of the floating window as JSON {x, y} (assistant/dock-model.js, early.js)
    assistantSession: "oa.assistant.session" // the id of the tab's conversation (assistant/chat-model.js)
  };
  /* The class of every key. An entry with `prefix` declares a family whose names the page makes up (one per management page, one per
     pipeline). A key with no entry is refused. */
  var REGISTRY = [
    { key: KEYS.theme, kind: "pref" },
    { key: KEYS.sidebar, kind: "pref" },
    { key: KEYS.cardNav, kind: "pref" },
    { key: KEYS.answerRail, kind: "pref" },
    { prefix: "oa-management-", kind: "pref" }, // the view, sort and step of a management page (components/management-page.js)
    { key: KEYS.nodeClipboard, kind: "session" },
    { key: KEYS.lastPipeline, kind: "session" },
    { key: KEYS.boardGroups, kind: "session" },
    { prefix: "oa-dry-run-card-", kind: "session" }, // the card last chosen for a pipeline (editor/dry-run-model.js)
    { key: KEYS.navSection, kind: "session" },
    { key: KEYS.assistantOpen, kind: "session" },
    { key: KEYS.assistantDock, kind: "session" },
    { key: KEYS.assistantPos, kind: "session" },
    { key: KEYS.assistantSession, kind: "session" }
  ];
  var dead = false; // the tombstone: set by a wipe, it keeps a late write from filling the session storage again (cleared by a new page load)
  var THEME_KEY = KEYS.theme;
  var SIDEBAR_KEY = KEYS.sidebar;
  var media = window.matchMedia("(prefers-color-scheme: dark)");
  var narrowQuery = window.matchMedia("(max-width: 640px), (max-height: 500px) and (max-width: 960px)");

  function kindOf(key) {
    if (typeof key !== "string") return null;
    for (var i = 0; i < REGISTRY.length; i++) {
      var entry = REGISTRY[i];
      if (entry.key === key || (entry.prefix && key.length > entry.prefix.length && key.indexOf(entry.prefix) === 0)) return entry.kind;
    }
    return null;
  }
  function areaOf(kind) {
    try { return kind === "pref" ? window.localStorage : kind === "session" ? window.sessionStorage : null; } catch { return null; }
  }
  /* The one door to storage. An unregistered key, a blocked storage and (for a session key) a page that has been wiped are all the same
     answer: nothing is read, written or removed. */
  function read(key) {
    var area = areaOf(kindOf(key));
    try { return area ? area.getItem(key) : null; } catch { return null; }
  }
  function write(key, value) {
    var kind = kindOf(key);
    if (!kind) { console.error("storage: the key is not registered: " + key); return; }
    if (kind === "session" && dead) return;
    try { areaOf(kind).setItem(key, value); } catch { /* storage unavailable or full */ }
  }
  function remove(key) {
    var area = areaOf(kindOf(key));
    try { if (area) area.removeItem(key); } catch { /* storage unavailable */ }
  }
  /* The same three calls as an area of the Web Storage API, for the code that takes a storage (assistant/chat-model.js and others). */
  function asArea(kind) {
    return {
      getItem: function (key) { return kindOf(key) === kind ? read(key) : null; },
      setItem: function (key, value) { if (kindOf(key) === kind) write(key, value); else console.error("storage: not a " + kind + " key: " + key); },
      removeItem: function (key) { if (kindOf(key) === kind) remove(key); }
    };
  }
  /* The name space of the application: every name it ever used for a key starts with one of these. */
  var OWN_NAME = /^(?:oa[-.]|openartifact-)/; // a pattern, not literals: the source scan reads a quoted start as a key
  function isOwnName(name) {
    return typeof name === "string" && OWN_NAME.test(name);
  }
  /* Removes from `area` every name of the application's own name space that the registry does not name as a preference: the session
     class (the clipboard, the board groups, the last pipeline and the dry-run card lived in localStorage before ADR-194) and every name
     no entry knows (a key an older version wrote). A name outside the name space belongs to another application on the same origin and
     stays. With `keepSession` a registered session key stays too (the cleanup at load: this tab's own session data must survive a reload). */
  function dropOwn(area, keepSession) {
    if (!area) return;
    try {
      var names = [];
      for (var i = 0; i < area.length; i++) names.push(area.key(i));
      names.forEach(function (name) {
        if (!isOwnName(name)) return;
        var kind = kindOf(name);
        if (kind === "pref" || (keepSession && kind === "session")) return;
        area.removeItem(name);
      });
    } catch { /* storage unavailable: nothing to remove */ }
  }
  /* Removes every key of the application's name space that is not a preference from both storages (ADR-194 5.4: the registry names what
     survives, the name space bounds what is removed, a name outside it is never touched), and sets the tombstone. */
  function wipe() {
    dead = true;
    dropOwn(areaOf("session"), false);
    dropOwn(areaOf("pref"), false);
  }
  // The first load after an upgrade: old copies and keys an older version wrote go, whether or not this page ever wipes.
  dropOwn(areaOf("pref"), false);
  dropOwn(areaOf("session"), true);

  var Theme = {
    stored: function () {
      var v = read(THEME_KEY);
      return v === "light" || v === "dark" ? v : null;
    },
    current: function () { return root.getAttribute("data-theme"); },
    apply: function (theme) {
      root.setAttribute("data-theme", theme);
      document.dispatchEvent(new CustomEvent("themechange", { detail: { theme: theme } }));
    },
    set: function (theme) {
      write(THEME_KEY, theme);
      // Enables the token transition (see tokens.css) only around a user-triggered switch.
      root.classList.add("theme-animating");
      Theme.apply(theme);
      window.clearTimeout(Theme._timer);
      Theme._timer = window.setTimeout(function () { root.classList.remove("theme-animating"); }, 320);
    },
    toggle: function () { Theme.set(Theme.current() === "dark" ? "light" : "dark"); },
    init: function () {
      Theme.apply(Theme.stored() || (media.matches ? "dark" : "light"));
      // Follow OS changes only while the user has not made an explicit choice.
      var onChange = function (e) { if (!Theme.stored()) Theme.apply(e.matches ? "dark" : "light"); };
      if (media.addEventListener) media.addEventListener("change", onChange);
    }
  };

  var Sidebar = {
    stored: function () {
      var v = read(SIDEBAR_KEY);
      return v === "collapsed" || v === "expanded" ? v : null;
    },
    current: function () { return root.getAttribute("data-sidebar"); },
    apply: function (state) {
      root.setAttribute("data-sidebar", state);
      document.dispatchEvent(new CustomEvent("sidebarchange", { detail: { state: state } }));
    },
    /* Narrow = portrait phones and phones on their side. Keep in sync with the CSS media
       query that turns the expanded sidebar into an overlay (components.css). */
    isNarrow: function () { return narrowQuery.matches; },
    /* On narrow screens the sidebar is only ever expanded temporarily (it overlays the board),
       so that state is NOT stored and the desktop preference survives. */
    toggle: function () {
      var next = Sidebar.current() === "collapsed" ? "expanded" : "collapsed";
      if (!Sidebar.isNarrow()) write(SIDEBAR_KEY, next);
      Sidebar.apply(next);
    },
    collapseIfNarrow: function () {
      if (Sidebar.isNarrow() && Sidebar.current() !== "collapsed") Sidebar.apply("collapsed");
    },
    desktopState: function () { return Sidebar.stored() || "expanded"; },
    init: function () {
      Sidebar.apply(Sidebar.isNarrow() ? "collapsed" : Sidebar.desktopState());
      // Entering a narrow layout always collapses; leaving it restores the desktop preference.
      var onChange = function (e) { Sidebar.apply(e.matches ? "collapsed" : Sidebar.desktopState()); };
      if (narrowQuery.addEventListener) narrowQuery.addEventListener("change", onChange);
    }
  };

  Theme.init();
  Sidebar.init();
  window.OpenArtifact = {
    Theme: Theme,
    Sidebar: Sidebar,
    keys: KEYS,
    storage: { read: read, write: write, remove: remove, kindOf: kindOf, wipe: wipe, entries: REGISTRY, session: asArea("session"), pref: asArea("pref") }
  };

  /* Privacy (ADR-194). Three things need no module and must not wait for one. */
  var onLogin = window.location.pathname === "/login";
  var signInUrl = function () { return "/login?next=" + encodeURIComponent(window.location.pathname); };
  // The login page holds nothing of an earlier person: it removes every session key. It never tells another tab (that is wipeAll's job).
  if (onLogin) wipe();
  /* Whether a submit goes to `path`: the path of the submit button's formaction if it has one, else of the form's action (a query string or
     an absolute URL of this origin does not hide it). */
  var leavesBy = function (form, submitter, path) {
    var target = (submitter && submitter.getAttribute && submitter.getAttribute("formaction")) || (form && form.getAttribute && form.getAttribute("action"));
    if (typeof target !== "string") return false;
    var origin = window.location.origin;
    if (origin && target.indexOf(origin) === 0) target = target.slice(origin.length);
    return target.split(/[?#]/)[0] === path;
  };
  // A sign-out wipes before the form leaves, so a failed or slow answer cannot leave the data of the person behind in this tab.
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (leavesBy(form, event.submitter, "/logout")) wipe();
  });
  /* A page restored from the back/forward cache shows what it showed at the time, whoever is signed in now: it is hidden at once
     (synchronously, before anything is painted) and shown again only when the server says the session is still good. 401: wiped and sent to
     the sign-in. The page's binding (<meta name="oa-binding">, masked per response, ADR-194) goes along in X-OA-Binding: 409 says the page was
     written for another sign-in or person, which is a change of identity: wiped and loaded again, so the server answers for who is signed in
     now. A page without a binding (open mode) is asked as before. Any other answer, no answer, or an answer that takes longer than ASK_LIMIT_MS: it stays hidden, asks once more, then
     loads again (which asks the server for the page). */
  var ASK_LIMIT_MS = 5000;
  var bindingOfPage = function () {
    var meta = typeof document.querySelector === "function" ? document.querySelector('meta[name="oa-binding"]') : null;
    return meta && meta.getAttribute ? meta.getAttribute("content") || null : null;
  };
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted || onLogin) return;
    root.hidden = true;
    var ask = function (again) {
      var retry = function () { if (again) ask(false); else window.location.reload(); };
      var control = typeof window.AbortController === "function" ? new window.AbortController() : null;
      var timer = window.setTimeout(function () { if (control) control.abort(); else retry(); }, ASK_LIMIT_MS);
      var page = bindingOfPage();
      var init = { cache: "no-store", credentials: "same-origin", signal: control ? control.signal : undefined };
      if (page) init.headers = { "X-OA-Binding": page };
      window.fetch("/api/session", init).then(function (response) {
        window.clearTimeout(timer);
        if (response.status === 204) root.hidden = false;
        else if (response.status === 409) { wipe(); window.location.reload(); }
        else if (response.status === 401) { wipe(); window.location.replace(signInUrl()); }
        else retry();
      }, function () { window.clearTimeout(timer); retry(); });
    };
    ask(true);
  });
})();
