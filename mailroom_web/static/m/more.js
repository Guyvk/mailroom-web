(function () {
  var d = document.getElementById("mmore");
  if (!d) return;
  var toggle = document.getElementById("theme-toggle");
  if (toggle) toggle.addEventListener("click", function () {
    var root = document.documentElement;
    var cur = root.getAttribute("data-appearance") ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = cur === "dark" ? "light" : "dark";
    root.setAttribute("data-appearance", next);
    try { localStorage.setItem("mr-theme", next); } catch (e) {}
  });
  var close = document.getElementById("mmoreClose");
  if (close) {
    close.hidden = false;
    close.addEventListener("click", function () { d.open = false; });
  }
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && d.open) { d.open = false; d.querySelector("summary").focus(); }
  });
  document.addEventListener("click", function (e) {
    if (d.open && !d.contains(e.target)) d.open = false;
  });
})();
