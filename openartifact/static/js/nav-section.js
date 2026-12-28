/* Runs while the sidebar is parsed (after its nav group and its toggle), before first paint: the nav group opens with an animation only
 * when the user arrives from outside it, and the toggle says what the stored state (theme.js has applied it to the page already) makes of
 * it, so a collapsed sidebar is not first announced as expanded. A classic script so that it needs no inline code. */
(function () {
  "use strict";
  var section = document.querySelector(".sidebar .nav-section");
  try {
    var key = window.OpenArtifact.keys.navSection;
    var was = window.OpenArtifact.storage.session.getItem(key) === "1";
    if (section && !was) section.classList.add("is-entering");
    window.OpenArtifact.storage.session.setItem(key, section ? "1" : "0");
  } catch { /* storage unavailable: no animation */ }
  var toggle = document.querySelector("[data-sidebar-toggle]");
  if (toggle && document.documentElement.getAttribute("data-sidebar") === "collapsed") {
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", toggle.getAttribute("data-label-collapsed"));
  }
})();
