(function () {
  var toggle = document.getElementById("theme-toggle");
  if (toggle) toggle.addEventListener("click", function () {
    var root = document.documentElement;
    var cur = root.getAttribute("data-appearance") || "light";
    var next = cur === "dark" ? "light" : "dark";
    root.setAttribute("data-appearance", next);
    try { localStorage.setItem("mr-theme", next); } catch (e) {}
  });

  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (!window.confirm(f.dataset.confirm)) e.preventDefault();
    });
  });

  // Mailbox form: the login is tested before anything is saved, which takes a few seconds. Say so, and take one press only.
  var boxForm = document.getElementById("mailbox-form"), saveBtn = document.getElementById("mailbox-save");
  if (boxForm && saveBtn) boxForm.addEventListener("submit", function (e) {
    if (boxForm.dataset.sending === "1") { e.preventDefault(); return; }
    boxForm.dataset.sending = "1";
    saveBtn.textContent = saveBtn.dataset.busy || saveBtn.textContent;
    saveBtn.setAttribute("aria-busy", "true");
  });
  window.addEventListener("pageshow", function () {        // back from the browser's page cache: the form works again
    if (boxForm && saveBtn && boxForm.dataset.sending === "1") window.location.reload();
  });

  // Mailbox form: "Test connection" tries what is typed, saved or not (the Mac's testCredentials). Nothing is saved.
  var testBtn = document.getElementById("mailbox-test");
  if (testBtn) testBtn.addEventListener("click", function () {
    var f = document.getElementById("mailbox-form"), out = document.getElementById("mailbox-test-result");
    out.className = ""; out.textContent = "Connecting...";
    fetch(testBtn.dataset.url, {method: "POST", body: new URLSearchParams(new FormData(f)),
                                headers: {"Content-Type": "application/x-www-form-urlencoded"}, credentials: "same-origin"})
      .then(function (r) { return r.json(); })
      .then(function (j) {
        out.className = j.ok ? "ok" : "error";
        out.textContent = (j.message || (j.ok ? "Connected." : "Refused.")) +
          (j.ok ? " Tested as typed. Press " + ((document.getElementById("mailbox-save") || {}).textContent || "Save") + " to keep it." : " Tested as typed; nothing was saved.");
      })
      .catch(function () { out.className = "error"; out.textContent = "The test did not run. Try again."; });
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
  // Settings: a line in the list opens its section and folds the others.
  var secs = Array.prototype.slice.call(document.querySelectorAll("details.sec"));
  Array.prototype.forEach.call(document.querySelectorAll(".sec-list a"), function (a) {
    a.addEventListener("click", function (e) {
      var target = document.querySelector(a.getAttribute("href"));
      if (!target) return;
      e.preventDefault();
      secs.forEach(function (d) { d.open = d === target; });
      target.scrollIntoView();
    });
  });

  // Settings: All and None open or fold every section.
  Array.prototype.forEach.call(document.querySelectorAll("[data-sec-all]"), function (b) {
    b.addEventListener("click", function () {
      var open = b.getAttribute("data-sec-all") === "open";
      secs.forEach(function (d) { d.open = open; });
    });
  });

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
