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
  // Two-step add screen (Gmail, iCloud, Yahoo, Fastmail): step 1 sends you to the provider for a code, step 2 takes it.
  // Without scripts both steps show one under the other and the form still works.
  var guide = boxForm && boxForm.dataset.guide === "1";
  var stepGet = document.getElementById("step-get"), stepCode = document.getElementById("step-code");
  var codeBox = document.getElementById("password"), shortMsg = document.getElementById("code-short");
  var codeLen = parseInt(boxForm && boxForm.dataset.len || "16", 10);
  var codeRe = null;
  try { codeRe = new RegExp("^(?:" + (boxForm && boxForm.dataset.pattern || "[a-z0-9]{16}") + ")$", "i"); } catch (e) {}
  function bare(v) { return (v || "").replace(/[\s-]+/g, ""); }
  function showStep(which, focus) {
    if (!stepGet || !stepCode) return;
    stepGet.hidden = which !== "get"; stepCode.hidden = which !== "code";
    var typed = stepGet.querySelector("input#username"), codeAddr = document.getElementById("code-addr");
    if (typed && codeAddr) {                       // the address was typed on step 1: step 2 names it too
      document.getElementById("code-addr-text").textContent = typed.value.trim();
      codeAddr.hidden = !typed.value.trim();
    }
    if (which === "code" && focus && codeBox) codeBox.focus();
    if (which === "get") window.scrollTo(0, 0);
  }
  if (guide && stepGet && stepCode) {
    showStep(boxForm.dataset.start === "code" ? "code" : "get", boxForm.dataset.start === "code");
    boxForm.querySelectorAll("[data-go]").forEach(function (a) {
      a.addEventListener("click", function (e) {
        if ((a.getAttribute("href") || "").charAt(0) === "#") e.preventDefault();   // the Google link itself opens its tab
        showStep(a.dataset.go, a.dataset.go === "code" && (a.getAttribute("href") || "").charAt(0) === "#");
      });
    });
    var back = function () { if (!document.hidden && !stepCode.hidden && codeBox && document.activeElement !== codeBox) codeBox.focus(); };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("focus", back);
    if (codeBox) codeBox.addEventListener("paste", function () {
      setTimeout(function () {
        if (codeRe && codeRe.test(bare(codeBox.value))) {
          if (boxForm.requestSubmit) boxForm.requestSubmit(); else if (saveBtn) saveBtn.click();
        }
      }, 0);
    });
  }
  if (boxForm && saveBtn) boxForm.addEventListener("submit", function (e) {
    if (guide && codeBox && bare(codeBox.value).length < codeLen) {
      e.preventDefault();
      if (shortMsg) shortMsg.hidden = false;
      showStep("code", true);
      return;
    }
    if (shortMsg) shortMsg.hidden = true;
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
      // Back to the row, or else to the opener.
      var back = d.closest("[data-row]") || d.querySelector("summary"); if (back) back.focus();
    });
  });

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

  // Settings: preselect the browser's timezone the first time (still UTC).
  var zone = document.getElementById("timezone");
  if (zone && zone.dataset.detectZone === "UTC") {
    try {
      var tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      Array.prototype.forEach.call(zone.options, function (o) { if (o.value === tz) zone.value = tz; });
    } catch (e) {}
  }
})();
