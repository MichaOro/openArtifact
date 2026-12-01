/* Runs while the page is parsed, before first paint: an assistant panel that was left open in this tab is open at once, without sliding in
 * on every page. A classic script (no inline code under the CSP); the full behaviour is `panel.js`. */
(function () {
  "use strict";
  try {
    if (sessionStorage.getItem(window.OpenArtifact.keys.assistantOpen) === "1") {
      document.documentElement.setAttribute("data-assistant", "open");
      var toggle = document.querySelector("[data-panel-toggle='assistant']");
      if (toggle) toggle.setAttribute("aria-expanded", "true");
    }
  } catch { /* storage unavailable: closed */ }
})();
