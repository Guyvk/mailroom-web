(function () {
  // light, dark, or match the system: resolved here, before first paint, to one attribute.
  try {
    var t = localStorage.getItem("mr-theme");
    if (t !== "dark" && t !== "light")
      t = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    document.documentElement.setAttribute("data-appearance", t);
  } catch (e) {}
})();
