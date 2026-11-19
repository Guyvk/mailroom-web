/* Settings: folded section cards like the Mac's renderSettings (nothing open the first time; the open ones are
   remembered per browser). Row buttons with data-post POST to the /m/api undo routes and reload. */
(function () {
  "use strict";
  var KEY = "mr-settings-open";
  var $ = function (id) { return document.getElementById(id); };
  var cards = Array.prototype.slice.call(document.querySelectorAll(".card.sec"));
  var csrf = document.body.getAttribute("data-csrf") || "";

  function store(v) { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch (e) { /* private window */ } }
  function load() { try { var v = JSON.parse(localStorage.getItem(KEY) || "[]"); return Array.isArray(v) ? v : []; } catch (e) { return []; } }
  function setOpen(id, on) {
    var c = $("sc-" + id); if (!c) return;
    c.classList.toggle("expanded", on);
    var h = c.querySelector(".sechead"); if (h) h.setAttribute("aria-expanded", on ? "true" : "false");
    var l = $("nav-" + id); if (l) l.classList.toggle("on", on);
  }
  function remember() { store(cards.filter(function (c) { return c.classList.contains("expanded"); }).map(function (c) { return c.id.slice(3); })); }
  function ids() { return cards.map(function (c) { return c.id.slice(3); }); }

  var want = load(), hash = (location.hash || "").replace("#", "").replace(/^(sec|sc)-/, ""), pre = document.getElementById("view-settings").getAttribute("data-open");
  want.forEach(function (id) { setOpen(id, true); });
  if (hash && $("sc-" + hash)) setOpen(hash, true);
  if (pre && $("sc-" + pre)) setOpen(pre, true);

  document.addEventListener("click", function (e) {
    var t = e.target;
    var f = t.closest("[data-flip]");
    if (f) { var id = f.getAttribute("data-flip"); setOpen(id, !$("sc-" + id).classList.contains("expanded")); remember(); return; }
    var g = t.closest("[data-go]");
    if (g) {
      var go = g.getAttribute("data-go");
      ids().forEach(function (i) { setOpen(i, i === go); });
      remember();
      var top = $("sc-" + go).getBoundingClientRect().top + window.scrollY - (document.querySelector("header").offsetHeight + 12);
      window.scrollTo(0, Math.max(0, top));
      return;
    }
    if (t.closest("#setAll")) { ids().forEach(function (i) { setOpen(i, true); }); remember(); return; }
    if (t.closest("#setNone")) { ids().forEach(function (i) { setOpen(i, false); }); remember(); return; }
    var p = t.closest("[data-post]");
    if (p) {
      p.disabled = true;
      var body = new URLSearchParams(); body.set("csrf_token", csrf);
      fetch(p.getAttribute("data-post"), { method: "POST", credentials: "same-origin", body: body, headers: { "X-CSRF-Token": csrf } })
        .then(function (r) { if (!r.ok) throw new Error("x"); location.reload(); })
        .catch(function () { p.disabled = false; p.title = "That did not work. Try again."; });
    }
  });

  var zone = $("timezone");                   // first time (still UTC): preselect the browser's zone
  if (zone && zone.getAttribute("data-detect-zone") === "UTC") {
    try {
      var tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      Array.prototype.forEach.call(zone.options, function (o) { if (o.value === tz) zone.value = tz; });
    } catch (e) { /* keep UTC */ }
  }

  var sel = $("appearance");
  if (sel) {
    var cur = "system";
    try { var t = localStorage.getItem("mr-theme"); if (t === "light" || t === "dark") cur = t; } catch (e) { /* none */ }
    sel.value = cur;
    sel.addEventListener("change", function () {
      var v = sel.value, root = document.documentElement, eff = v;
      try { if (v === "system") localStorage.removeItem("mr-theme"); else localStorage.setItem("mr-theme", v); } catch (e) { /* none */ }
      if (v === "system") eff = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
      root.setAttribute("data-appearance", eff);
    });
  }
})();
