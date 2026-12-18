// Sets the saved theme before the first paint (loaded in <head>, classic script, so no flash of the wrong theme).
// Dark is the default; the same key is used by app.js.
(function () {
  var theme = "dark";
  try { if (window.localStorage.getItem("sb-theme") === "light") theme = "light"; } catch (e) { /* storage blocked: stay dark */ }
  document.documentElement.setAttribute("data-theme", theme);
})();
