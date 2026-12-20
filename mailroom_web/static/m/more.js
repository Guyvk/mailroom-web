/* The header: the Help menu (Esc and a click outside close it) and, for the demo, the light/dark switch. */
(function () {
  var d = document.getElementById("hmenu");
  var toggle = document.getElementById("theme-toggle");
  if (toggle) toggle.addEventListener("click", function () {
    var root = document.documentElement;
    var cur = root.getAttribute("data-appearance") || "light";
    var next = cur === "dark" ? "light" : "dark";
    root.setAttribute("data-appearance", next);
    try { localStorage.setItem("mr-theme", next); } catch (e) {}
  });
  if (!d) return;
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && d.open) { d.open = false; d.querySelector("summary").focus(); }
  });
  document.addEventListener("click", function (e) {
    if (d.open && !d.contains(e.target)) d.open = false;
  });
})();
