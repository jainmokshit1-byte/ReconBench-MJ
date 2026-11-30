/* global window, document */
// Applies the stored light/dark choice before first paint (kept external so a strict CSP allows it).
(function () {
  var theme = "light";
  try {
    var stored = window.localStorage.getItem("rb-theme");
    if (stored === "light" || stored === "dark") theme = stored;
    else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) theme = "dark";
  } catch {
    // Storage blocked: fall back to light.
  }
  if (window.location.pathname.indexOf("/login") === 0) theme = "light";
  document.documentElement.dataset.theme = theme;
  var motion = "full";
  try { if (window.localStorage.getItem("rb-motion") === "reduce") motion = "reduce"; } catch { /* storage blocked */ }
  document.documentElement.dataset.motion = motion;
})();
