/* Runs while the page is parsed, before first paint: an assistant panel that was left open in this tab is open at once, without sliding in
 * on every page, and one that floats (card 277) is at its place at once, without a jump. A classic script (no inline code under the CSP);
 * the full behaviour is `panel.js` and `dock.js`. */
(function () {
  "use strict";
  var keys = window.OpenArtifact.keys;
  var root = document.documentElement;
  try {
    if (sessionStorage.getItem(keys.assistantOpen) === "1") {
      root.setAttribute("data-assistant", "open");
      var toggle = document.querySelector("[data-panel-toggle='assistant']");
      if (toggle) toggle.setAttribute("aria-expanded", "true");
    }
  } catch { /* storage unavailable: closed */ }
  try {
    if (sessionStorage.getItem(keys.assistantDock) === "floating") {
      root.setAttribute("data-assistant-dock", "floating");
      var pos = JSON.parse(sessionStorage.getItem(keys.assistantPos));
      if (pos && typeof pos.x === "number" && typeof pos.y === "number" && isFinite(pos.x) && isFinite(pos.y)) {
        root.style.setProperty("--assistant-float-x", pos.x + "px");
        root.style.setProperty("--assistant-float-y", pos.y + "px");
      }
    }
  } catch { /* storage unavailable or a value that is no JSON: the window floats at the default place */ }
})();
