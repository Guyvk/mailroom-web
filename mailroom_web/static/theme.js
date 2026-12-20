(function () {
  document.documentElement.classList.add("js");     // the pages show their Save buttons only while this is missing
  // Light, dark, or the same as the device, resolved here before first paint to one attribute.
  // Like the Mac, light is the default: the design is a light one, and someone who never touched
  // the setting sees it. "system" is a choice that is stored (mr-theme = system) and then followed
  // while the page is open, not only at load.
  var q = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function pref() {
    try {
      var t = localStorage.getItem("mr-theme");
      return t === "dark" || t === "system" ? t : "light";
    } catch (e) { return "light"; }
  }
  function apply() {
    var p = pref();
    var dark = p === "dark" || (p === "system" && !!(q && q.matches));
    document.documentElement.setAttribute("data-appearance", dark ? "dark" : "light");
  }
  try { if (localStorage.getItem("mr-compact") === "1") document.documentElement.style.setProperty("--row-pad", "8px"); } catch (e) {}
  apply();
  if (q && q.addEventListener) q.addEventListener("change", function () { if (pref() === "system") apply(); });
  window.mrApplyAppearance = apply;
})();
