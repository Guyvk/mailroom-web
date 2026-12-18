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
  if (pre && $("sc-" + pre)) {
    setOpen(pre, true);
    var pc = $("sc-" + pre), hd = document.querySelector("header");   /* a save lands on its own section, not the top */
    window.scrollTo(0, Math.max(0, pc.getBoundingClientRect().top + window.scrollY - ((hd ? hd.offsetHeight : 0) + 12)));
  }

  /* A refused save comes back with what was typed (names and values, never passwords): put it back. */
  var view = $("view-settings"), typedRaw = view && view.getAttribute("data-typed");
  if (typedRaw) {
    try {
      var typed = JSON.parse(typedRaw), act = view.getAttribute("data-typed-action");
      Array.prototype.forEach.call(document.querySelectorAll("form"), function (f) {
        if (f.getAttribute("action") !== act) return;
        Object.keys(typed).forEach(function (name) {
          var els = Array.prototype.filter.call(f.elements, function (x) { return x.name === name; });
          els.forEach(function (el, i) {
            var vals = typed[name];
            if (el.type === "checkbox" || el.type === "radio") { el.checked = vals.indexOf(el.value) > -1; }
            else if (el.type !== "hidden" && el.type !== "file" && el.type !== "password") { el.value = vals[Math.min(i, vals.length - 1)] === undefined ? "" : vals[i] !== undefined ? vals[i] : ""; }
          });
        });
      });
    } catch (e) { /* the page still shows the message */ }
  }

  document.addEventListener("click", function (e) {
    var t = e.target;
    var sh = t.closest("[data-show]");
    if (sh) {
      var box = $(sh.getAttribute("data-show")), on = box.type === "password";
      box.type = on ? "text" : "password"; sh.textContent = on ? "Hide" : "Show"; sh.setAttribute("aria-pressed", on ? "true" : "false");
      return;
    }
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
        .then(function (r) {
          if (!r.ok) throw new Error("x");
          var title = p.getAttribute("data-undo-title");
          if (!title) { location.reload(); return null; }
          /* "Back on the board" says so, with an Undo (the Mac's unarchiveOpp), and the row leaves the list. */
          return r.json().catch(function () { return {}; }).then(function (j) {
            var row = p.closest(".srow"); if (row) row.hidden = true;
            toast(title, p.getAttribute("data-undo-text") || "", j.undo ? function () {
              var b2 = new URLSearchParams(); b2.set("csrf_token", csrf);
              fetch(j.undo, { method: "POST", credentials: "same-origin", body: b2, headers: { "X-CSRF-Token": csrf } }).then(function () { location.reload(); });
            } : null);
          });
        })
        .catch(function () { p.disabled = false; toast("That did not work", "Try again.", null, true); });
    }
  });

  var zone = $("timezone");                   // first time (still UTC): preselect the browser's zone
  if (zone && zone.getAttribute("data-detect-zone") === "UTC") {
    try {
      var tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      Array.prototype.forEach.call(zone.options, function (o) { if (o.value === tz) zone.value = tz; });
    } catch (e) { /* keep UTC */ }
  }

  /* A small toast (the Mac's: a title, a line, an Undo), built with textContent only. */
  function toast(title, text, undo, bad) {
    var host = $("toasts"); if (!host) return;
    var t = document.createElement("div"); t.className = bad ? "toast bad" : "toast ok";
    var tt = document.createElement("div"); tt.className = "tt"; tt.textContent = title;
    var x = document.createElement("button"); x.type = "button"; x.className = "tclose"; x.textContent = "×"; x.setAttribute("aria-label", "Dismiss");
    tt.appendChild(x); t.appendChild(tt);
    var tx = document.createElement("div"); tx.className = "tx"; tx.textContent = text; t.appendChild(tx);
    function drop() { t.classList.add("out"); setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200); }
    x.addEventListener("click", drop);
    if (undo) {
      var a = document.createElement("div"); a.className = "tact";
      var b = document.createElement("button"); b.type = "button"; b.className = "tbtn"; b.textContent = "Undo";
      b.addEventListener("click", function () { undo(); drop(); });
      a.appendChild(b); t.appendChild(a);
    }
    host.appendChild(t); setTimeout(drop, 8000);
  }

  /* Sent: the x puts a line away (per browser; the send itself stays recorded), with an Undo, like the Mac. */
  var SENT_KEY = "mr-sent-away";
  function sentAway() { try { var v = JSON.parse(localStorage.getItem(SENT_KEY) || "[]"); return Array.isArray(v) ? v : []; } catch (e) { return []; } }
  function saveAway(v) { try { localStorage.setItem(SENT_KEY, JSON.stringify(v.slice(-200))); } catch (e) { /* none */ } }
  function drawSent() {
    var away = sentAway(), shown = 0;
    Array.prototype.forEach.call(document.querySelectorAll("#sentList .srow"), function (r) {
      var gone = away.indexOf(r.getAttribute("data-sent-id")) > -1;
      r.hidden = gone; if (!gone) shown++;
    });
    var none = $("sentNone"); if (none) none.hidden = shown > 0;
    var badge = document.querySelector("#sc-sent .secbadge"); if (badge) badge.textContent = shown ? String(shown) : "none";
  }
  if ($("sentList")) {
    if (window.MrDates) Array.prototype.forEach.call(document.querySelectorAll("#sentList [data-iso]"), function (s) {
      var t = MrDates.fmt(s.getAttribute("data-iso"), true); if (t) s.textContent = t;
    });
    drawSent();
    document.addEventListener("click", function (e) {
      var b = e.target.closest("[data-sent-away]"); if (!b) return;
      var id = b.getAttribute("data-sent-away"), v = sentAway();
      if (v.indexOf(id) < 0) v.push(id);
      saveAway(v); drawSent();
      toast("Put away", "Out of the list. The send is still recorded.", function () {
        saveAway(sentAway().filter(function (x) { return x !== id; })); drawSent();
      });
    });
  }

  /* Handled: "Show them all again" brings back every handled conversation (each is one ordinary undo). */
  var again = $("showAgain");
  if (again) again.addEventListener("click", function () {
    var urls = Array.prototype.map.call(document.querySelectorAll('#scb-handled [data-post*="/rules/conversation/"]'), function (b) { return b.getAttribute("data-post"); });
    if (!urls.length) return;
    again.disabled = true;
    var chain = Promise.resolve();
    urls.forEach(function (u) {
      chain = chain.then(function () {
        var body = new URLSearchParams(); body.set("csrf_token", csrf);
        return fetch(u, { method: "POST", credentials: "same-origin", body: body, headers: { "X-CSRF-Token": csrf } })
          .then(function (r) { if (!r.ok) throw new Error("x"); });
      });
    });
    chain.then(function () { location.reload(); }).catch(function () { again.disabled = false; again.textContent = "That did not work. Try again."; });
  });

  /* Handled: "Keep handled messages in the digest" (the Mac's PREFS.showHandled, per browser). */
  var keep = $("showDone");
  if (keep) {
    try { keep.checked = localStorage.getItem("mr-show-handled") === "1"; } catch (e) { /* none */ }
    keep.addEventListener("change", function () {
      try { if (keep.checked) localStorage.setItem("mr-show-handled", "1"); else localStorage.removeItem("mr-show-handled"); } catch (e) { /* none */ }
    });
  }

  /* Display: the Mac's three-way night mode (light, dark, match my system, which follows the device live) and
     compact rows. Both are per browser (the theme must be known before first paint, see static/theme.js). */
  var box = $("appearance");
  if (box) {
    var dq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    var mode = function () { try { var t = localStorage.getItem("mr-theme"); return t === "dark" || t === "system" ? t : "light"; } catch (e) { return "light"; } };
    var paint = function () {
      var cur = mode();
      Array.prototype.forEach.call(box.querySelectorAll("input"), function (r) {
        r.checked = r.value === cur;
        r.closest(".topt").classList.toggle("picked", r.checked);
      });
      var now = $("sysnow"); if (now) now.textContent = dq && dq.matches ? "dark" : "light";
    };
    var apply = function () {
      var m = mode(), eff = m === "system" ? (dq && dq.matches ? "dark" : "light") : m;
      document.documentElement.setAttribute("data-appearance", eff);
    };
    box.addEventListener("change", function (e) {
      var v = e.target.value;
      try { localStorage.setItem("mr-theme", v); } catch (x) { /* none */ }
      apply(); paint();
    });
    if (dq && dq.addEventListener) dq.addEventListener("change", function () { if (mode() === "system") { apply(); paint(); } });
    paint();
  }
  var dense = $("p_dense");
  if (dense) {
    try { dense.checked = localStorage.getItem("mr-compact") === "1"; } catch (e) { /* none */ }
    dense.addEventListener("change", function () {
      try { if (dense.checked) localStorage.setItem("mr-compact", "1"); else localStorage.removeItem("mr-compact"); } catch (e) { /* none */ }
      document.documentElement.style.setProperty("--row-pad", dense.checked ? "8px" : "15px");
    });
  }
})();
