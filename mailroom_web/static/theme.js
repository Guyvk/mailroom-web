(function () {
  // light, dark, or match the system: resolved here, before first paint, to one attribute.
  try {
    var t = localStorage.getItem("mr-theme");
    if (t !== "dark" && t !== "light")
      t = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    document.documentElement.setAttribute("data-appearance", t);
    // Compact rows (Settings, Display): the Mac's 8px row padding instead of 15px.
    if (localStorage.getItem("mr-compact") === "1") document.documentElement.style.setProperty("--row-pad", "8px");
    // "Match my system" follows the device while the page is open, like the Mac.
    var saved = localStorage.getItem("mr-theme");
    if (window.matchMedia && saved !== "dark" && saved !== "light") {
      var q = window.matchMedia("(prefers-color-scheme: dark)");
      if (q.addEventListener) q.addEventListener("change", function () {
        var m = localStorage.getItem("mr-theme");
        if (m !== "dark" && m !== "light") document.documentElement.setAttribute("data-appearance", q.matches ? "dark" : "light");
      });
    }
  } catch (e) {}
})();
