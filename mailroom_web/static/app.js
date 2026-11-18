(function () {
  var toggle = document.getElementById("theme-toggle");
  if (toggle) toggle.addEventListener("click", function () {
    var root = document.documentElement;
    var cur = root.getAttribute("data-theme") ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = cur === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("mr-theme", next); } catch (e) {}
  });

  var test = document.getElementById("test-btn");
  if (test) test.addEventListener("click", function () {
    var form = document.getElementById("mailbox-form");
    var out = document.getElementById("test-result");
    out.className = "hint"; out.textContent = "Testing...";
    fetch(test.dataset.url, { method: "POST", body: new FormData(form), credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (j) { out.textContent = j.message; out.className = j.ok ? "hint ok" : "hint error"; })
      .catch(function () { out.textContent = "Could not run the test."; out.className = "hint error"; });
  });

  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (!window.confirm(f.dataset.confirm)) e.preventDefault();
    });
  });

  // Sheets (Later, More, Wrong pile, the bar's More): one open at a time,
  // Escape closes and gives the focus back to the opener.
  var sheets = Array.prototype.slice.call(document.querySelectorAll("details.sheet"));
  sheets.forEach(function (d) {
    var opened = 0;
    d.addEventListener("toggle", function () {
      if (!d.open) return;
      opened = Date.now();
      sheets.forEach(function (o) { if (o !== d) o.open = false; });
    });
    var panel = d.querySelector(".panel");
    // A sheet covers the spot that opened it: a second quick press must not hit what slid in.
    if (panel) panel.addEventListener("click", function (e) {
      if (Date.now() - opened < 400) { e.preventDefault(); e.stopPropagation(); }
    }, true);
    var close = d.querySelector("[data-close]");
    if (close) {
      close.hidden = false;
      close.addEventListener("click", function () {
        d.open = false;
        var back = d.closest("[data-row]") || d.querySelector("summary"); if (back) back.focus();
      });
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    sheets.forEach(function (d) {
      if (!d.open) return;
      d.open = false;
      // Back to the row (so j, k, r, e, l go on working) or else to the opener.
      var back = d.closest("[data-row]") || d.querySelector("summary"); if (back) back.focus();
    });
    var h = document.getElementById("help"); if (h) h.hidden = true;
  });

  // Today: keyboard. j/k move, r reply, e done, l later, / piles, ? help.
  var rows = Array.prototype.slice.call(document.querySelectorAll("[data-row]"));
  var cur = -1;
  function focusRow(i) {
    if (!rows.length) return;
    cur = Math.max(0, Math.min(rows.length - 1, i));
    rows.forEach(function (r) { r.classList.remove("current"); });
    rows[cur].classList.add("current");
    rows[cur].focus();
  }
  if (!document.querySelector("[data-keys], #help")) return;
  document.addEventListener("keydown", function (e) {
    var t = e.target, tag = t && t.tagName;
    var inLater = e.key === "l" && t && t.closest && t.closest("[data-key-later]");
    if ((tag === "BUTTON" || tag === "SUMMARY" || tag === "A") && !inLater) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    var row = cur >= 0 ? rows[cur] : null;
    if (e.key === "j") focusRow(cur + 1);
    else if (e.key === "k") focusRow(cur < 0 ? 0 : cur - 1);
    else if (e.key === "r" && row) { var a = row.querySelector("[data-key-reply]"); if (a) a.click(); }
    else if (e.key === "e" && row) { var f = row.querySelector("[data-key-done]"); if (f) (f.requestSubmit ? f.requestSubmit() : f.submit()); }
    else if (e.key === "l" && row) {
      var d = row.querySelector("[data-key-later]");
      if (d) { d.open = !d.open; var b = d.open ? d.querySelector(".panel button") : row; if (b) b.focus(); }
    }
    else if (e.key === "/") { e.preventDefault(); window.location.href = "/piles/newsletters"; }
    else if (e.key === "?") { var h = document.getElementById("help"); if (h) h.hidden = !h.hidden; }
  });

  // Settings: preselect the browser's timezone the first time (still UTC).
  var zone = document.getElementById("timezone");
  if (zone && zone.dataset.detectZone === "UTC") {
    try {
      var tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      Array.prototype.forEach.call(zone.options, function (o) { if (o.value === tz) zone.value = tz; });
    } catch (e) {}
  }
})();
