/* The settings popup. The gear opens it over the page you are on (it fetches /settings?fragment=1); /settings itself
   draws it in place. Esc, Done and a click outside close it, focus stays inside and goes back to the gear. Without this
   script everything still works: the gear is a link to /settings and every list item a link to its page.
   Built with textContent only (CSP: no inline script, no HTML strings from data). */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var RET = "mr-settings-return";
  var HASH = { login: "account", mailboxes: "mailboxes", warnings: "mailboxes", morning: "morning", display: "look", ai: "ai",
    intake: "form", welcome: "form", boards: "pipeline", tags: "contacts", fields: "contacts", imports: "contacts",
    rhythm: "words", apps: "apps", categories: "digest", corrections: "digest", data: "data" };
  var MOVED = { start: "/getting-started", reminders: "/m/today?list=reminders", handled: "/m/today?list=handled",
    sent: "/m/today?list=sent", archived: "/m/pipeline?list=archived" };
  var opener = null, dirty = false, inPlace = false, trap = null;

  function ssGet() { try { return sessionStorage.getItem(RET) || ""; } catch (e) { return ""; } }
  function ssSet(v) { try { sessionStorage.setItem(RET, v); } catch (e) { /* none */ } }
  function safePath(p) { return /^\/(?!\/)[^\s]*$/.test(p || "") && p.indexOf("/settings") !== 0 ? p : "/"; }

  function show(pop, id) {
    var secs = pop.querySelectorAll(".sp-sec"), found = false;
    Array.prototype.forEach.call(secs, function (s) { var on = s.getAttribute("data-page") === id; s.hidden = !on; if (on) found = true; });
    if (!found) return false;
    Array.prototype.forEach.call(pop.querySelectorAll(".sp-ni"), function (a) {
      var on = a.getAttribute("data-page") === id; a.classList.toggle("on", on);
      if (on) { a.setAttribute("aria-current", "page"); var adv = a.closest("details"); if (adv) adv.open = true; } else a.removeAttribute("aria-current");
    });
    pop.setAttribute("data-level", "page");
    var main = pop.querySelector(".sp-main"); if (main) main.scrollTop = 0;
    return true;
  }

  function close(force) {
    var pop = $("spop"); if (!pop) return;
    if (dirty && !force) { var k = $("spKeep"); if (k) { k.hidden = false; var b = $("spStay"); if (b) b.focus(); } return; }
    document.removeEventListener("keydown", trap, true);
    if (inPlace) { location.href = safePath(ssGet()); return; }
    var host = $("spHost"); if (host) host.textContent = "";
    document.body.style.overflow = "";
    dirty = false;
    if (opener && opener.focus) opener.focus();
  }

  function focusables(pop) {
    return Array.prototype.filter.call(pop.querySelectorAll('a[href],button,input,select,textarea,summary,[tabindex="0"]'), function (e) {
      return !e.disabled && e.type !== "hidden" && !e.closest("[hidden]") && e.offsetParent !== null;
    });
  }

  function init(pop) {
    var ov = $("spOv");
    document.body.style.overflow = "hidden";
    var done = $("spDone"); if (done) done.setAttribute("href", inPlace ? safePath(ssGet()) : "#");
    trap = function (e) {
      if (!$("spop")) return;
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(false); return; }
      if (e.key !== "Tab") return;
      var f = focusables($("spop")); if (!f.length) return;
      var first = f[0], last = f[f.length - 1], a = document.activeElement;
      if (!pop.contains(a)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && a === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && a === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", trap, true);
    ov.addEventListener("mousedown", function (e) { if (e.target === ov) close(false); });
    var on = pop.querySelector(".sp-ni.on") || pop.querySelector(".sp-ni");
    if (!pop.hasAttribute("tabindex")) pop.setAttribute("tabindex", "-1");
    (on || pop).focus();

    // Look is kept per browser, so its status line is read here, not by the server
    var mode = "light"; try { mode = localStorage.getItem("mr-theme") || "light"; } catch (x) { /* none */ }
    var say = mode === "dark" ? "dark" : mode === "system" ? "matches device" : "light";
    Array.prototype.forEach.call(pop.querySelectorAll('a.sp-ni[data-page="look"] span, #spp-look .sp-sec-h .p'), function (n) { n.textContent = say; });
    // an old address: #sec-... or #ai
    var h = (location.hash || "").replace("#", "").replace(/^(sec|sc)-/, "");
    if (inPlace && h) {
      if (MOVED[h]) { location.replace(MOVED[h]); return; }
      if (HASH[h]) show(pop, HASH[h]);
    }

    window.addEventListener("hashchange", function () {          // an old #sec-... link followed while the popup is open
      var hh = (location.hash || "").replace("#", "").replace(/^(sec|sc)-/, "");
      if (inPlace && $("spop")) { if (MOVED[hh]) location.replace(MOVED[hh]); else if (HASH[hh]) show($("spop"), HASH[hh]); }
    });
    pop.addEventListener("click", function (e) {
      var t = e.target;
      var a = t.closest("a.sp-ni");
      if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) {
        e.preventDefault();
        var id = a.getAttribute("data-page"); show(pop, id);
        if (inPlace && history.replaceState) { try { history.replaceState(null, "", "/settings?page=" + id); } catch (x) { /* none */ } }
        return;
      }
      if (t.closest("#spBack")) { e.preventDefault(); pop.setAttribute("data-level", "list"); return; }
      if (t.closest("#spDone")) { e.preventDefault(); close(false); return; }
      if (t.closest("#spStay")) { $("spKeep").hidden = true; return; }
      if (t.closest("#spLeave")) { close(true); return; }
      var sp = t.closest("[data-show-panel]");
      if (sp) {
        var box = $(sp.getAttribute("data-show-panel")), open = box.hidden;
        box.hidden = !open; sp.setAttribute("aria-expanded", open ? "true" : "false");
        if (open) { var f = box.querySelector("input"); if (f) f.focus(); }
        return;
      }
      var mv = t.closest("[data-move]");
      if (mv) { moveTab(mv); return; }
      var mt = t.closest("[data-mbtest]");
      if (mt) { testMailbox(mt); return; }
    });
    pop.addEventListener("input", function (e) {
      var t = e.target;
      if (t.closest("form") && !t.hasAttribute("data-auto") && t.type !== "hidden") { dirty = true; }
    });
    pop.addEventListener("submit", function (e) {
      var f = e.target;
      if (f.hasAttribute("data-confirm") && !window.confirm(f.getAttribute("data-confirm"))) { e.preventDefault(); return; }
      dirty = false;
    });
    pop.addEventListener("change", function (e) {
      var t = e.target;
      if (t.hasAttribute("data-auto") && t.closest("form[data-autosave]")) autosave(t);
    });
    Array.prototype.forEach.call(pop.querySelectorAll("[data-auto]"), function (c) { c.setAttribute("data-prev", c.type === "checkbox" ? (c.checked ? "1" : "") : c.value); });
    Array.prototype.forEach.call(pop.querySelectorAll(".movers"), function (m) { m.hidden = false; });
    // Advanced is folded and opens by itself when the open page is in it (server side); a page switch does it too.
  }

  function autosave(ctl) {
    var form = ctl.closest("form"), state = form.querySelector(".spstate");
    var prev = ctl.getAttribute("data-prev") || "";
    function say(t, cls) { if (state) { state.textContent = t; state.className = "spstate" + (cls ? " " + cls : ""); } }
    function revert(msg) {
      if (ctl.type === "checkbox") ctl.checked = prev === "1"; else ctl.value = prev;
      say(msg || "That did not work. It was put back.", "bad");
    }
    say("Saving...", "");
    var body = new URLSearchParams(new FormData(form));        // read before the boxes are switched off (a disabled box sends nothing)
    var ctrls = form.querySelectorAll("button,input,select"); Array.prototype.forEach.call(ctrls, function (c) { c.disabled = true; });
    fetch(form.getAttribute("action"), { method: "POST", credentials: "same-origin", body: body, redirect: "follow" })
      .then(function (r) {
        return r.text().then(function (txt) {
          Array.prototype.forEach.call(ctrls, function (c) { c.disabled = false; });
          if (r.ok && /[?&]ai_error=/.test(r.url || "")) {   // a refused AI change redirects to a normal page with the reason
            revert(); location.href = r.url; return;
          }
          if (r.ok) {
            ctl.setAttribute("data-prev", ctl.type === "checkbox" ? (ctl.checked ? "1" : "") : ctl.value);
            say("Saved", "ok"); return;
          }
          var m = /id="settingsRefused"[^>]*>([^<]*)</.exec(txt);
          var msg = m ? m[1].replace(/&amp;/g, "&").replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">") : "";
          revert(msg);
        });
      })
      .catch(function () { Array.prototype.forEach.call(ctrls, function (c) { c.disabled = false; }); revert(); });
  }

  function moveTab(btn) {
    var row = btn.closest("[data-tabrow]"), up = btn.getAttribute("data-move") === "up";
    var other = up ? row.previousElementSibling : row.nextElementSibling;
    while (other && !other.hasAttribute("data-tabrow")) other = up ? other.previousElementSibling : other.nextElementSibling;
    if (!other) return;
    var a = row.querySelector('input[name^="order_"]'), b = other.querySelector('input[name^="order_"]');
    var t = a.value; a.value = b.value; b.value = t;
    if (up) row.parentNode.insertBefore(row, other); else row.parentNode.insertBefore(other, row);
    dirty = true; btn.focus();
  }

  function testMailbox(btn) {
    var f = btn.closest("form"), out = f.querySelector("[data-mbresult]");
    out.textContent = "Connecting...";
    fetch(btn.getAttribute("data-mbtest"), { method: "POST", credentials: "same-origin", body: new URLSearchParams(new FormData(f)) })
      .then(function (r) { return r.json(); })
      .then(function (j) { out.textContent = (j.message || (j.ok ? "Connected." : "Refused.")) + (j.ok ? " Tested as typed. Press Save changes to keep it." : " Tested as typed; nothing was saved."); })
      .catch(function () { out.textContent = "The test did not run. Try again."; });
  }

  function loadScripts() {
    ["settings.js", "categories.js", "tags.js"].forEach(function (n) {
      var s = document.createElement("script"); s.src = "/static/m/" + n + "?r=" + Date.now(); s.async = false; document.body.appendChild(s);
    });
  }

  function open(page) {
    if ($("spop")) return;
    var gear = $("gearBtn");
    opener = gear; inPlace = false; dirty = false;
    ssSet(location.pathname + location.search);
    fetch("/settings?fragment=1" + (page ? "&page=" + encodeURIComponent(page) : ""), { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error("x"); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        var ov = doc.getElementById("spOv"); if (!ov) throw new Error("x");
        var host = $("spHost"); host.textContent = "";
        host.appendChild(document.importNode(ov, true));
        var pop = $("spop"); if (page === null) pop.setAttribute("data-level", "list");
        init(pop); loadScripts();
      })
      .catch(function () { location.href = "/settings" + (page ? "?page=" + encodeURIComponent(page) : ""); });
  }

  var gear = $("gearBtn");
  if (gear) gear.addEventListener("click", function (e) {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault(); open(null);
  });
  var pre = $("spop");
  if (pre) { inPlace = true; opener = null; init(pre); }
})();
