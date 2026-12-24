/* Digest view (carbon copy of the Mac page), step 38b: buckets, threads that fold, message cards.
   Everything is built with textContent (CSP: no inline script, no innerHTML from mail). */
(function () {
  "use strict";
  var csrf = document.body.getAttribute("data-csrf") || "";
  var D = null, off = {}, doneIds = {}, toastN = 0, query = "";
  var TOAST_MS = 30000;                       /* the Mac keeps a notice for 30 seconds */

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function btn(cls, text, title, fn) {
    var b = el("button", cls, text);
    b.type = "button";
    if (title) b.title = title;
    b.addEventListener("click", function (ev) { ev.stopPropagation(); fn(ev); });
    return b;
  }
  /* Web only: when the session has ended the server answers with the login page. Trying again never works then,
     so go to the login page, which brings you back here. */
  function signedOut(r) {
    if (!(r.redirected && /\/login(\?|$)/.test(r.url))) return false;
    window.location.href = "/login?next=" + encodeURIComponent("/m/today");
    return true;
  }
  function post(url, data) {
    var body = new URLSearchParams(data || {});
    body.set("csrf_token", csrf);
    return fetch(url, { method: "POST", credentials: "same-origin", body: body,
      headers: { Accept: "application/json" } }).then(function (r) {
      if (signedOut(r)) throw new Error("signed out");
      if (!r.ok) throw new Error("http " + r.status);
      return r.json();
    });
  }
  function getJson(url) {
    return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } }).then(function (r) {
      if (signedOut(r)) throw new Error("signed out");
      if (!r.ok) throw new Error("http " + r.status);
      return r.json();
    });
  }
  /* Like post, but a refusal comes back as data ({ok:false, error}) so the page can show the server's plain words. */
  function postJ(url, data) {
    var body = new URLSearchParams();
    Object.keys(data || {}).forEach(function (k) {
      [].concat(data[k]).forEach(function (v) { body.append(k, v); });
    });
    body.set("csrf_token", csrf);
    return fetch(url, { method: "POST", credentials: "same-origin", body: body, headers: { Accept: "application/json" } })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { j.status = r.status; return j; }); });
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  /* The Mac's date wording (today 14:05 / yesterday / Thu / 13 Nov / 13 Nov 2025), in the user's time zone. */
  function when(r) {
    if (!r.date) return "";
    var t = window.MrDates ? MrDates.fmt(r.date, true) : "";
    return t && t !== r.date ? t : (r.day ? r.day + " " + r.time : "");
  }

  /* Web addresses in a message become links: http and https only, escaped (text nodes), a new tab, noopener.
     Mirrors mailroom_web/linkify.py. Nothing else (javascript:, data:, mailto:) is ever made into a link. */
  function linkify(node, text) {
    node.textContent = "";
    var re = /https?:\/\/[^\s<>"'`]+/gi, pos = 0, m;
    while ((m = re.exec(text))) {
      var url = m[0], tail = "";
      while (url && ".,;:!?)]}>\u2019\u201d".indexOf(url.slice(-1)) >= 0) {
        if (url.slice(-1) === ")" && url.split("(").length >= url.split(")").length) break;
        tail = url.slice(-1) + tail; url = url.slice(0, -1);
      }
      var ok = false;
      try { var u = new URL(url); ok = (u.protocol === "http:" || u.protocol === "https:") && !!u.host && url.length <= 2000; } catch (e) { ok = false; }
      if (!ok) continue;
      node.appendChild(document.createTextNode(text.slice(pos, m.index)));
      var a = document.createElement("a");
      a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; a.textContent = url;
      node.appendChild(a);
      node.appendChild(document.createTextNode(tail));
      pos = m.index + m[0].length;
    }
    node.appendChild(document.createTextNode(text.slice(pos)));
  }
  /* The exact date and clock time in the user's zone, beside the relative words in the row. */
  function fullWhen(r) { return r.date && window.MrDates && MrDates.full ? MrDates.full(r.date) : ""; }

  /* ---- toasts (left column, like the Mac) ---- */
  function toast(kind, title, text, actions, node, opts) {
    opts = opts || {};
    var host = document.getElementById("toasts"), iv = null;
    var t = el("div", "toast " + kind + (opts.countdown ? " keep" : ""));   /* a send's countdown is never closed for you */
    var tt = el("div", "tt", title);
    var x = btn("tclose", "×", "Dismiss", function () { drop(); });
    x.setAttribute("aria-label", "Dismiss");
    tt.appendChild(x);
    t.appendChild(tt);
    var tx = null;
    if (text || opts.countdown) { tx = el("div", "tx", text || ""); t.appendChild(tx); }
    if (node) t.appendChild(node);
    if (opts.countdown && tx) {                    /* a send that can still be undone counts down, like the Mac */
      var left = opts.countdown;
      var say = function () { tx.textContent = opts.countdownText(left); };
      say();
      iv = setInterval(function () {
        left--;
        if (left <= 0) { clearInterval(iv); iv = null; tx.textContent = opts.countdownDone; return; }
        say();
      }, 1000);
    }
    if (actions && actions.length) {
      var a = el("div", "tact");
      actions.forEach(function (ac) { a.appendChild(btn("tbtn", ac[0], "", function () { ac[1](); if (!ac[2]) drop(); })); });   /* a third item true keeps the notice up */
      t.appendChild(a);
    }
    function drop() {
      if (iv) { clearInterval(iv); iv = null; }
      t.classList.add("out");
      setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200);
    }
    host.appendChild(t);
    toastN++;
    /* Newest at the bottom, which with a full stack is below the fold (the Mac scrolls it into view). */
    try { t.scrollIntoView({ block: "nearest" }); } catch (e) { /* old browser */ }
    if (!opts.sticky) setTimeout(drop, opts.ms || TOAST_MS);
    return { drop: drop };
  }
  /* A Done / Undo notice must never sit on top of another box (Remind me, Wrong bucket, a dialog): it closes when
     one opens. Problems stay, and so does the countdown of a reply that can still be undone. */
  function closeNotices() {
    [].forEach.call(document.querySelectorAll("#toasts .toast:not(.bad):not(.keep) .tclose"), function (b) { b.click(); });
  }
  /* ---- the Mac's in-page dialog (the page's #modal), built with textContent only ---- */
  function closeModal() {
    document.getElementById("mscrim").classList.remove("on");
    document.getElementById("modal").classList.remove("on");
  }
  var modalActions = [];
  function askModal(title, body, actions) {
    closeNotices();
    modalActions = actions;
    var modal = document.getElementById("modal"), foot = document.getElementById("mFoot"), mb = document.getElementById("mBody");
    document.getElementById("mTitle").textContent = title;
    mb.textContent = ""; mb.appendChild(body);
    foot.textContent = "";
    var safe = null;
    actions.forEach(function (a) {
      var b = el("button", "btn " + (a.cls || ""), a.label);
      b.type = "button";
      b.addEventListener("click", function () { closeModal(); if (a.fn) a.fn(); });
      if (a.safe) safe = b;
      foot.appendChild(b);
    });
    document.getElementById("mscrim").classList.add("on");
    modal.classList.add("on");
    (safe || foot.lastChild).focus();
  }
  /* Escape picks the safe option (Cancel / Keep), never a destructive one; the dark part around the dialog does nothing. */
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape" || !document.getElementById("modal").classList.contains("on")) return;
    var i = -1;
    modalActions.forEach(function (a, n) { if (i < 0 && a.safe) i = n; });
    var a = modalActions[i > -1 ? i : modalActions.length - 1];
    closeModal();
    if (a && a.fn) a.fn();
  });
  function para(text, cls) { return el("p", cls || "", text); }
  function failed() { toast("bad", "That did not work", "Nothing was changed. Try again."); }

  /* ---- data ---- */
  var first = true, pollTimer = null, pendingRender = false;
  /* True while anything in the list is being written or is open: a typed reply, a focused box,
     an open reply form, the Remind me / Wrong bucket sheets, the new-category form. */
  function editing() {
    var list = document.getElementById("list");
    if (document.getElementById("catform")) return true;
    if (!list) return false;
    var a = document.activeElement;
    if (a && list.contains(a) && /^(TEXTAREA|INPUT|SELECT)$/.test(a.tagName)) return true;
    var boxes = list.querySelectorAll("textarea, input[type=text], input[type=date]");
    for (var i = 0; i < boxes.length; i++) if (boxes[i].value && boxes[i].value.trim()) return true;
    return !!list.querySelector(".msg.expanded .reply, .laterq, .fix, .sending");
  }
  /* b12: while the first sync runs, ask the small status call; the whole Digest is loaded only when it changed. */
  function watch() {
    return fetch("/m/api/digest/status", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http"); return r.json(); })
      .then(function (s) {
        if (D && s.stamp === D.stamp && s.reading) { pollTimer = setTimeout(function () { pollTimer = null; watch(); }, 5000); return; }
        return load();
      })
      .catch(function () { load(); });
  }
  function load() {
    /* The old pages' undo bar (?rule= / ?later= / ?pile=) comes back from the server as a toast. */
    var qs = first ? window.location.search : "";
    return fetch("/m/api/digest" + qs, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http"); return r.json(); })
      .then(function (d) {
        D = d;
        if (!first) renderHealth();
        /* A re-render rebuilds every card, so it never happens while someone is typing or has an open
           reply, draft, sheet or form: the new data is kept and shown when the editor is closed. */
        if (editing() && !first) pendingRender = true; else { pendingRender = false; render(); }
        if (first) {
          first = false;
          var want = parseInt(new URLSearchParams(window.location.search).get("open"), 10);
          startToasts(d);
          /* "Reply" on an opened message lands here with that message open and its reply box ready;
             mail too old for the Digest falls back to the plain reply page. */
          if (want) { if (document.getElementById("m" + want)) reopen(want); else window.location.replace("/messages/" + want + "/reply"); }
        }
        /* First sync still running: look again every 5 seconds until it is done. */
        if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
        if (d.first_sync && d.first_sync.length) pollTimer = setTimeout(function () { pollTimer = null; watch(); }, 5000);
        else if (pendingRender) pollTimer = setTimeout(function () { pollTimer = null; if (!editing()) { pendingRender = false; render(); } else load(); }, 5000);
      })
      .catch(function () { document.getElementById("lede").textContent = "Could not load. Reload the page."; });
  }
  /* The Mac's warning toasts, shown once when the page opens: an undo bar left by the
     change that sent you here, mailboxes that could not be read. Nothing here is about mail content except what is already on the page. */
  function startToasts(d) {
    if (window.history && history.replaceState && window.location.search) history.replaceState(null, "", "/m/today");
    if (d.connected && !d.replies_off) toast("ok", "Connected", "Connected. Reading your mail, this can take a minute.");
    if (d.replies_off) {
      toast("warn", "Connected", "Replies are off for now: the outgoing (sending) server did not accept the login. Reading your mail works. Fix it under Settings > Mailboxes.");
    }
    if (d.note) {
      toast("ok", "Done", d.note.text, [["Undo", function () {
        post(d.note.action).then(function () { load(); }).catch(failed);
      }]]);
    }
    /* Contact reminders and project next steps that are due are the Mac's reminder cards (static/m/reminders.js),
       on every page, and stay until you press Done or set a new date. Mail that has come back wears a "back" tag. */
    renderHealth();
  }
  /* The Mac's warning pill: one notice for all the mailboxes that could not be read, in the same column as the
     reminders. It stays (no timer) until you put it away with the cross; putting it away is remembered on this
     device by its wording, so a different sentence brings it back. Undo restores it. */
  var HEALTH_KEY = "mr-health-off";
  function healthOff() {
    try { var v = JSON.parse(localStorage.getItem(HEALTH_KEY) || "[]"); return Array.isArray(v) ? v : []; } catch (e) { return []; }
  }
  function setHealthOff(list) { try { localStorage.setItem(HEALTH_KEY, JSON.stringify(list)); } catch (e) { /* private mode */ } }
  function healthId(label) { return "hw-" + String(label).toLowerCase().replace(/[^a-z0-9]+/g, "-"); }
  function healthItems() {
    var bad = (D && D.problems) || [], out = [];
    if (bad.length) out.push({ label: bad.length + " of " + (D.accounts || bad.length) + (D.accounts === 1 ? " account" : " accounts") + " did not fetch",
      lines: bad.map(function (b) { return b.label + " — " + b.error; }).concat(["Fix it under Settings > Mailboxes."]) });
    return out;
  }
  function renderHealth() {
    var box = document.getElementById("toasts"), off = healthOff();
    if (!box || !D) return;
    var items = healthItems().filter(function (i) { return off.indexOf(i.label) === -1; });
    var wanted = {};
    items.forEach(function (i) { wanted[healthId(i.label)] = 1; });
    [].forEach.call(box.querySelectorAll(".toast.warn.hw"), function (t) { if (!wanted[t.id]) t.parentNode.removeChild(t); });
    items.forEach(function (i) {
      if (document.getElementById(healthId(i.label))) return;
      var t = el("div", "toast warn bad hw"); t.id = healthId(i.label);
      var tt = el("div", "tt", i.label);
      var x = btn("tclose", "×", "Put this away. It comes back if the wording changes.", function () { putAway(i.label); });
      x.setAttribute("aria-label", "Put this away");
      tt.appendChild(x); t.appendChild(tt);
      var tx = el("div", "tx");
      i.lines.forEach(function (l, n) { if (n) tx.appendChild(document.createElement("br")); tx.appendChild(document.createTextNode(l)); });
      t.appendChild(tx);
      box.appendChild(t);
    });
  }
  function putAway(label) {
    var off = healthOff(); if (off.indexOf(label) === -1) off.push(label);
    setHealthOff(off); renderHealth();
    toast("ok", "Put away", label + " — put away on this device.", [["Undo", function () {
      setHealthOff(healthOff().filter(function (k) { return k !== label; })); renderHealth();
    }]], null, { ms: 6000 });
  }
  function matches(r) {
    if (!query) return true;
    return [r.from, r.subject, r.preview, r.email, r.mailbox].some(function (v) {
      return String(v || "").toLowerCase().indexOf(query) > -1;
    });
  }
  function laterHits() { return (D.later_items || []).filter(matches); }
  /* Handled rows are sent by the server flagged `done` (and a press in this page marks the same in memory). They are
     out of every count; a search finds them and Settings, "Keep handled messages in the digest" shows them, struck
     through (the Mac's showHandled). */
  function isDone(r) { return !!(r.done || doneIds[r.id]); }
  function showHandled() { try { return localStorage.getItem("mr-show-handled") === "1"; } catch (e) { return false; } }
  function live(items) { return items.filter(function (r) { return !isDone(r) && matches(r); }); }
  function shownRows(items) { return (query || showHandled()) ? items.filter(matches) : live(items); }

  /* ---- lede, sub, pills ---- */
  function bold(parent, text) { parent.appendChild(el("b", "", text)); }
  function header() {
    var lede = document.getElementById("lede"), sub = document.getElementById("sub");
    lede.textContent = ""; sub.textContent = "";
    if (!D.mailboxes) {
      bold(lede, "Add your first mailbox.");
      sub.textContent = "Mailroom reads your mail and changes nothing in it.";
      var add = el("a", "btn primary addbox", "Add a mailbox");
      add.href = "/mailboxes/new";
      sub.appendChild(document.createElement("br"));
      sub.appendChild(add);
      return;
    }
    var all = [];
    D.buckets.forEach(function (b) { all = all.concat(b.items); });
    if (D.first_sync && D.first_sync.length && !all.length && !query) {
      bold(lede, "Reading your mail.");
      sub.textContent = "Your first mailbox is being read. This page refreshes by itself.";
      return;
    }
    var pool = all.filter(matches), lv = live(all);
    var need = live(D.buckets[0].items).length;
    var unread = 0;
    D.buckets.forEach(function (b) { if (!off[b.id]) live(b.items).forEach(function (r) { if (r.unread) unread++; }); });
    if (query) {
      var lh = laterHits(), n = pool.length + lh.length;
      bold(lede, n ? n + (n === 1 ? " message matches" : " messages match") : "Nothing matches");
      lede.appendChild(document.createTextNode(" \u201c" + query + "\u201d."));
      if (lh.length) {
        lede.appendChild(document.createTextNode(" Put off until later: " + lh.map(function (r) {
          return r.from + " \u2014 " + r.subject;
        }).join("; ") + "."));
      }
      sub.textContent = "Searching " + D.total + " archived messages. " +
        (pool.length - lv.length) + " of the matches " + (pool.length - lv.length === 1 ? "is" : "are") + " handled.";
      return;
    }
    if (!D.total && !all.length) {                 /* web only: nothing has been read yet, so nothing is "handled" */
      var nbad = (D.problems || []).length;
      bold(lede, nbad ? "Mailroom could not read your mail." : "No mail yet.");
      sub.textContent = nbad ? "The login was refused or the server did not answer. " : "Your mailbox has no mail from the last months. Mailroom checks again by itself.";
      if (nbad) { var fix = el("a", "btn primary addbox", "Open Mailboxes"); fix.href = "/mailboxes"; sub.appendChild(document.createElement("br")); sub.appendChild(fix); }
      return;
    }
    if (lv.length) {
      bold(lede, need + (need === 1 ? " thread needs" : " threads need") + " you.");
      lede.appendChild(document.createTextNode(" " + unread + " unread in what you are showing."));
    } else if (D.later) {
      bold(lede, "Nothing waiting.");
      lede.appendChild(document.createTextNode(" " + (D.total) + " handled, " + D.later + " put off until later."));
    } else {
      bold(lede, "Nothing left.");
      lede.appendChild(document.createTextNode(D.total === 1 ? " The 1 message is handled." : " All " + D.total + " messages are handled."));
    }
    sub.appendChild(document.createTextNode(D.total + (D.total === 1 ? " inbox message across " : " inbox messages across ") + (D.accounts || "all") + (D.accounts === 1 ? " account. " : " accounts. ")));
    bold(sub, D.human + " written by a person");
    sub.appendChild(document.createTextNode(", " + (D.total - D.human) + " declare themselves as list mail."));
    if (D.later) {
      sub.appendChild(document.createTextNode(" "));
      bold(sub, D.later + " put off");
      sub.appendChild(document.createTextNode(" until a morning you picked, listed under Reminders, below the buckets."));
    }
  }
  /* Jump to a bucket. Un-hides it first: asking to go somewhere and landing nowhere because it was hidden is a
     dead end with no explanation. The page lands under the sticky header, not behind it (the Mac's goBucket). */
  function goBucket(id) {
    if (off[id]) { off[id] = false; render(); }
    var target = document.getElementById("b-" + id);
    if (!target) return;
    var h = document.querySelector("header");
    window.scrollTo(0, Math.max(0, target.getBoundingClientRect().top + window.scrollY - ((h ? h.offsetHeight : 0) + 12)));
  }
  function pills() {
    var box = document.getElementById("pills");
    box.textContent = "";
    if (!D.mailboxes) return;
    D.buckets.forEach(function (b) {
      var n = live(b.items).length;
      if (!n) return;
      var p = el("span", "pill" + (off[b.id] ? " off" : ""));
      var dot = el("button", "dot");
      dot.type = "button";
      dot.style.setProperty("background", off[b.id] ? "transparent" : b.color);
      dot.style.setProperty("border-color", b.color);
      dot.title = (off[b.id] ? "Show " : "Hide ") + b.name;
      dot.addEventListener("click", function () { off[b.id] = !off[b.id]; render(); });
      var lbl = el("button", "lbl");
      lbl.type = "button";
      lbl.title = "Jump to " + b.name;
      lbl.appendChild(el("span", "nm", b.short || b.name));
      lbl.appendChild(document.createTextNode(" "));
      lbl.appendChild(el("b", "", String(n)));
      lbl.addEventListener("click", function () { goBucket(b.id); });
      p.appendChild(dot); p.appendChild(lbl);
      box.appendChild(p);
    });
    var plus = el("span", "pill add");
    var pb = btn("lbl", "+", "New bucket", function () { newCategory(); });
    pb.setAttribute("aria-label", "New bucket");
    plus.appendChild(pb);
    box.appendChild(plus);
  }

  /* Jump to a bucket. Un-hides it first: asking to go somewhere and landing nowhere because it was hidden is a
     dead end with no explanation. Lands just under the sticky page header, as on the Mac. */
  function goBucket(id) {
    if (off[id]) { off[id] = false; render(); }
    var target = document.getElementById("b-" + id), h = document.querySelector("header");
    if (!target) return;
    var top = target.getBoundingClientRect().top + window.scrollY - ((h ? h.offsetHeight : 0) + 12);
    window.scrollTo(0, Math.max(0, top));
  }

  /* ---- a new category, inline (slice 43). The typed name stays in the box when saving fails. ---- */
  var SWATCHES = ["#00e599", "#f5c563", "#a78bfa", "#6366f1", "#94a3b8", "#86efac", "#f87171", "#38bdf8", "#fb923c", "#f472b6", "#2dd4bf"];
  function newCategory(after) {
    var old = document.getElementById("catform");
    if (old) { old.parentNode.removeChild(old); if (!after) return; }
    var f = el("form", "fix on catnew"); f.id = "catform";
    f.appendChild(el("div", "fl", "A new bucket. It sorts mail by the rules you add in Settings > Digest."));
    var inp = el("input", "catname"); inp.type = "text"; inp.maxLength = 60; inp.placeholder = "Name, for example Clients";
    inp.setAttribute("aria-label", "Bucket name");
    f.appendChild(inp);
    var color = SWATCHES[Math.floor(Math.random() * SWATCHES.length)];
    var sw = el("div", "fb");
    SWATCHES.forEach(function (c) {
      var x = btn("sw", "", "Colour " + c, function () { color = c; mark(); });
      x.setAttribute("aria-label", "Colour " + c);
      var d = el("span", "dot"); d.style.setProperty("background", c); x.appendChild(d);
      x.dataset.c = c; sw.appendChild(x);
    });
    function mark() { [].forEach.call(sw.children, function (x) { x.setAttribute("aria-pressed", x.dataset.c === color ? "true" : "false"); }); }
    mark();
    f.appendChild(sw);
    var err = el("div", "fl caterr"); err.setAttribute("role", "alert"); f.appendChild(err);
    var go = el("button", "act", "Add bucket"); go.type = "submit";
    var no = btn("act", "Cancel", "", function () { if (f.parentNode) f.parentNode.removeChild(f); });
    var row = el("div", "fs"); row.appendChild(go); row.appendChild(no); f.appendChild(row);
    f.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { ev.stopPropagation(); no.click(); } });
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var name = inp.value.trim();
      if (!name) { err.textContent = "Give it a name."; inp.focus(); return; }
      go.disabled = true; err.textContent = "";
      var body = new URLSearchParams({ name: name, color: color, csrf_token: csrf });
      fetch("/m/api/categories", { method: "POST", credentials: "same-origin", body: body, headers: { Accept: "application/json" } })
        .then(function (r) { return r.json().catch(function () { return { ok: false, error: "That did not work." }; }); })
        .then(function (x) {
          go.disabled = false;
          if (!x.ok) { err.textContent = x.error || "That did not work. Your text is still here."; return; }
          if (f.parentNode) f.parentNode.removeChild(f);
          toast("ok", "Bucket added", "\u201c" + name + "\u201d is empty until you add rules in Settings > Digest, or move a sender into it.",
            [["Undo", function () { post(x.undo).then(load).catch(failed); }]]);
          if (after) after(x.id);
          load();
        })
        .catch(function () { go.disabled = false; err.textContent = "That did not work. Your text is still here; try again."; });
    });
    var list = document.getElementById("pills");
    list.parentNode.insertBefore(f, list.nextSibling);
    inp.focus();
  }

  /* ---- actions ---- */
  /* Keyboard: the first message gets the focus from the skip link, and after Handled the focus goes to the next row
     (or the one before it), not back to the top of the page. */
  function focusRow(msg) {
    if (!msg) return false;
    msg.setAttribute("tabindex", "-1");
    msg.focus();
    return true;
  }
  var skipLink = document.getElementById("skipmsg");
  if (skipLink) skipLink.addEventListener("click", function (ev) {
    var first = document.querySelector("#list .msg");
    if (!first) return;                         /* nothing drawn yet: the link falls back to the list itself */
    ev.preventDefault();
    focusRow(first);
    try { first.scrollIntoView({ block: "start" }); } catch (e) { /* old browser */ }
  });
  function nextRowId(headId) {
    var all = [].map.call(document.querySelectorAll("#list .msg"), function (n) { return n.id; });
    var at = all.indexOf("m" + headId);
    return at < 0 ? { after: [], before: [] } : { after: all.slice(at + 1), before: all.slice(0, at).reverse() };
  }
  function focusAfterDone(near) {
    var gone = function (id) { var n = document.getElementById(id); return !n || n.classList.contains("done"); };
    var pick = near.after.concat(near.before).filter(function (id) { return !gone(id); })[0];
    if (!focusRow(pick && document.getElementById(pick))) {
      var h = document.querySelector("#list .bhead h2"); if (h) { h.setAttribute("tabindex", "-1"); h.focus(); }
    }
  }
  function markDone(ids, headId) {
    var near = nextRowId(headId);
    post("/m/api/messages/" + headId + "/done").then(function (r) {
      ids.forEach(function (i) { doneIds[i] = true; });
      render();
      focusAfterDone(near);
      toast("ok", "Done", "It leaves the digest. Mailroom changes nothing in your mailbox.",
        [["Undo", function () {
          post(r.undo).then(function () { ids.forEach(function (i) { delete doneIds[i]; }); load(); }).catch(failed);
        }]]);
    }).catch(failed);
  }
  /* Remind me: the Mac's words. The server keeps the reminder; Undo takes it away again. */
  function later(row, date) {
    post("/m/api/messages/" + row.id + "/later", { choice: "date", date: date }).then(function (r) {
      doneIds[row.id] = true; render();
      toast("ok", "Put off until " + remindShort(date),
        (row.subject || "(no subject)") + "\nBack on " + remindDateText(date) + " at 07:00, in the same place.",
        [["Undo", function () {
          post(r.undo).then(function () { delete doneIds[row.id]; load(); })
            .catch(function () { toast("bad", "Reminder unchanged", "Nothing was changed. Try again."); });
        }]]);
    }).catch(function () { toast("bad", "Not put off", "Something went wrong.\n\nThe message is still in the digest."); });
  }
  function bringBack(row) {
    var was = { date: row.remind_date, id: row.id };
    post("/m/api/reminders/" + row.reminder_id + "/undo").then(function () {
      load();
      toast("ok", "Reminder cleared", (row.subject || "That message") + "\nBack in the digest now.",
        was.date ? [["Undo", function () {
          post("/m/api/messages/" + was.id + "/later", { choice: "date", date: was.date, restore: "yes" }).then(function () { load(); })
            .catch(function () { toast("bad", "Not put back", "Nothing was changed. Try again."); });
        }]] : null);
    }).catch(function () { toast("bad", "Reminder unchanged", "Nothing was changed. Try again."); });
  }
  /* ---- Events: Add to calendar / This is not an invitation (the Mac's calendarDialog). The rules read the stored
     subject and preview; every field is yours to correct; Save gives a .ics file (nothing is written to a mailbox or a
     calendar, nothing goes to a third party). A sender or domain marked "not an invitation" loses the button. ---- */
  function calSkipped(r) {
    var skips = (D && D.calendar_skips) || [], a = (r.email || "").toLowerCase(), dom = a.split("@")[1] || "";
    return skips.indexOf("message:" + r.id) > -1 || (a && skips.indexOf("from:" + a) > -1) || (dom && skips.indexOf("domain:" + dom) > -1);
  }
  function calendarOpen(r) {
    postJ("/m/api/messages/" + r.id + "/calendar", {}).then(function (d) {
      if (!d.ok) throw new Error("x");
      calendarDialog(r, d.fields);
    }).catch(function () { toast("bad", "Could not read the event", "Try again in a moment."); });
  }
  function calendarDialog(r, f) {
    var box = el("div", "caldlg"), inputs = {};
    box.appendChild(para("Filled in by rules from the subject and the start of the mail. Check the date: a wrong one you can see and fix is better than a right one you never looked at.", "hint"));
    [["title", "Title", f.title], ["date", "Date (YYYY-MM-DD)", f.date], ["start", "Starts (HH:MM)", f.start], ["end", "Ends (HH:MM)", f.end], ["location", "Where", f.location]].forEach(function (x) {
      var row = el("div", "cf"), lab = el("label", "", x[1]), inp = el("input", "mlink"); inp.type = "text"; inp.value = x[2] || ""; inp.autocomplete = "off";
      lab.htmlFor = inp.id = "cal_" + x[0]; inputs[x[0]] = inp; row.appendChild(lab); row.appendChild(inp); box.appendChild(row);
    });
    var nrow = el("div", "cf"), nl = el("label", "", "Notes"), nt = el("textarea", "mlink"); nt.rows = 5; nt.value = f.notes || ""; nl.htmlFor = nt.id = "cal_notes"; inputs.notes = nt;
    nrow.appendChild(nl); nrow.appendChild(nt); box.appendChild(nrow);
    var skipRow = el("label", "calskip"), skip = el("input"); skip.type = "checkbox"; skip.id = "cal_skip";
    skipRow.appendChild(skip); skipRow.appendChild(document.createTextNode(" This is not an invitation (stop offering Calendar for mail from " + (r.email || "this sender") + ")"));
    box.appendChild(skipRow);
    askModal("Add to calendar", box, [
      { label: "Save calendar file", cls: "primary", fn: function () {
        if (skip.checked) { calSkip(r); return; }
        var data = {}; Object.keys(inputs).forEach(function (k) { data[k] = inputs[k].value; });
        postJ("/m/api/messages/" + r.id + "/calendar", data).then(function (d) {
          if (!d.ok) { toast("bad", "Not saved", d.error || "Check the date and times."); return; }
          var a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([d.ics], { type: "text/calendar" })); a.download = d.filename;
          document.body.appendChild(a); a.click(); a.parentNode.removeChild(a);
          toast("ok", "Calendar file saved", d.filename + "\nOpen it to add it to your calendar.");
        }).catch(failed);
      } },
      { label: "Cancel", safe: true }]);
  }
  function calSkip(r) {
    postJ("/m/api/calendar/skip", { kind: "sender", match: (r.email || "").toLowerCase() }).then(function (d) {
      if (!d.ok) throw new Error("x");
      D.calendar_skips = d.skips; render();
      toast("ok", "Not an invitation", "Calendar is not offered for mail from " + r.email + " any more.", [["Undo", function () {
        postJ("/m/api/calendar/skip", { kind: "sender", match: (r.email || "").toLowerCase(), clear: "yes" }).then(function (u) { D.calendar_skips = u.skips || []; render(); }).catch(failed);
      }]]);
    }).catch(failed);
  }
  function track(row) {
    if (row.opp_url) { window.location.href = row.opp_url; return; }       /* already an opp: open it, never a second one */
    /* The Mac's trackOpp: the pipeline opens its New opportunity dialog for this message (nothing is made until Add
       is pressed there). A sender not in the CRM yet is added in the same step by that dialog. */
    getJson("/m/api/messages/" + row.id + "/opp-seed").then(function (s) {
      if (s.opp_id) { window.location.href = "/m/pipeline?opp=" + s.opp_id; return; }
      window.location.href = "/m/pipeline?message=" + encodeURIComponent(row.id);
    }).catch(failed);
  }

  /* ---- message card ---- */
  function tag(cls, text) { return el("span", "tag" + (cls ? " " + cls : ""), text); }
  /* The Mac's Remind me sheet: four quick mornings and a month calendar (weeks start Monday), the day shows
     highlighted in both places. Days are worked out from the user's own today, so "Saturday" is the next Saturday
     after today. Redrawn in place so the month you are looking at does not jump. */
  var MONN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var DAYL = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  var MONL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  function ymd(ms) { var d = new Date(ms); return d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate()); }
  function dayMs(iso) { var p = iso.split("-"); return Date.UTC(+p[0], +p[1] - 1, +p[2]); }
  function remindShort(iso) { var d = new Date(dayMs(iso)); return d.getUTCDate() + " " + MONN[d.getUTCMonth()]; }
  function remindDateText(iso) { var d = new Date(dayMs(iso)); return DAYL[d.getUTCDay()] + " " + d.getUTCDate() + " " + MONL[d.getUTCMonth()]; }
  function todayOf() { return window.MrDates && MrDates.todayIso ? MrDates.todayIso() : ymd(Date.now()); }
  function remindChoices(todayIso) {
    var base = dayMs(todayIso), tomorrow = base + 86400000;
    function next(dow) { var t = tomorrow; while (new Date(t).getUTCDay() !== dow) t += 86400000; return t; }
    var seen = {}, out = [];
    [["Tomorrow", tomorrow], ["Saturday", next(6)], ["Monday", next(1)], ["In a week", base + 7 * 86400000]].forEach(function (c) {
      var iso = ymd(c[1]);
      if (seen[iso]) return;                       /* on a Friday, tomorrow IS Saturday */
      seen[iso] = 1; out.push({ label: c[0], iso: iso });
    });
    return out;
  }
  function boldPara(parts, cls) {                  /* ["text ", ["bold"], " text"] without innerHTML */
    var p = el("p", cls || "");
    parts.forEach(function (x) { if (typeof x === "string") p.appendChild(document.createTextNode(x)); else p.appendChild(el("b", "", x[0])); });
    return p;
  }
  function remindSheet(row) {
    closeNotices();
    /* The Mac's REMIND_HOUR: it comes back at 07:00, so today can still be picked until then. */
    var todayIso = todayOf(), tomorrowIso = ymd(dayMs(todayIso) + 86400000), lastIso = ymd(dayMs(todayIso) + 366 * 86400000);
    var firstIso = (window.MrDates && MrDates.nowHour && MrDates.nowHour() < 7) ? todayIso : tomorrowIso;
    var existing = row.reminder_id && row.remind_date ? row.remind_date : "";
    var pending = existing && existing >= firstIso;            /* still waiting: a day that can be kept */
    var start = dayMs(pending ? existing : firstIso), sd = new Date(start);
    var pick = { year: sd.getUTCFullYear(), month: sd.getUTCMonth(), chosen: pending ? existing : "" };
    var box = el("div", "rmsheet");
    box.appendChild(para("This message leaves the digest until the morning of the day you pick, and comes back in the same place \u2014 same bucket, same order. Nothing is sent, nothing is marked read, and the message itself is not touched.", "hint"));
    if (existing) box.appendChild(boldPara(pending ? ["Currently due back ", [remindDateText(existing)], "."]
      : ["It came back on ", [remindDateText(existing)], ". Picking a date puts it off again."], "hint"));
    var quick = el("div", "rmquick"), cal = el("div", "rmcal"), sum = el("p", "rmsum");
    function summary() {
      sum.textContent = "";
      if (!pick.chosen) { sum.textContent = "Pick a day. It comes back that morning, at 07:00."; return; }
      sum.appendChild(document.createTextNode("Back on "));
      sum.appendChild(el("b", "", remindDateText(pick.chosen)));
      sum.appendChild(document.createTextNode(", at 07:00 \u2014 before the day's first fetch."));
    }
    function choose(iso) {
      if (iso < firstIso || iso > lastIso) return;
      pick.chosen = iso;
      var d = new Date(dayMs(iso)); pick.year = d.getUTCFullYear(); pick.month = d.getUTCMonth();
      redraw();
    }
    function drawQuick() {
      quick.textContent = "";
      remindChoices(todayIso).forEach(function (c) {
        var b = el("button", "rmq" + (pick.chosen === c.iso ? " on" : ""), c.label); b.type = "button";
        b.appendChild(el("span", "", remindShort(c.iso)));
        b.addEventListener("click", function () { choose(c.iso); });
        quick.appendChild(b);
      });
    }
    function step(n) { var d = new Date(Date.UTC(pick.year, pick.month + n, 1)); pick.year = d.getUTCFullYear(); pick.month = d.getUTCMonth(); redraw(); }
    function drawCal() {
      cal.textContent = "";
      var first = new Date(Date.UTC(pick.year, pick.month, 1)), lead = (first.getUTCDay() + 6) % 7;
      var days = new Date(Date.UTC(pick.year, pick.month + 1, 0)).getUTCDate();
      var top = el("div", "rmtop");
      var prev = el("button", "rmnav", "\u2039"); prev.type = "button"; prev.title = "The month before"; prev.setAttribute("aria-label", "The month before");
      var nxt = el("button", "rmnav", "\u203a"); nxt.type = "button"; nxt.title = "The month after"; nxt.setAttribute("aria-label", "The month after");
      prev.addEventListener("click", function () { step(-1); }); nxt.addEventListener("click", function () { step(1); });
      top.appendChild(prev); top.appendChild(el("b", "", MONL[pick.month] + " " + pick.year)); top.appendChild(nxt);
      cal.appendChild(top);
      var dow = el("div", "rmdow");
      ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].forEach(function (d) { dow.appendChild(el("span", "", d)); });
      cal.appendChild(dow);
      var grid = el("div", "rmgrid"), n;
      for (n = 0; n < lead; n++) grid.appendChild(el("span", "rmpad"));
      for (n = 1; n <= days; n++) (function (day) {
        var iso = pick.year + "-" + pad(pick.month + 1) + "-" + pad(day);
        var b = el("button", "rmday" + (pick.chosen === iso ? " on" : "") + (iso === todayIso ? " today" : ""), String(day)); b.type = "button";
        if (iso < firstIso) { b.disabled = true; b.title = "That morning has already gone by"; }
        else if (iso > lastIso) { b.disabled = true; b.title = "More than a year away"; }
        b.addEventListener("click", function () { choose(iso); });
        grid.appendChild(b);
      })(n);
      cal.appendChild(grid);
    }
    function redraw() { drawQuick(); drawCal(); summary(); }
    redraw();
    box.appendChild(quick); box.appendChild(cal); box.appendChild(sum);
    var actions = [{ label: "Remind me", cls: "primary", fn: function () {
      if (!pick.chosen) { toast("bad", "No day picked", "Nothing was put off \u2014 pick a day in the calendar and press Remind me."); return; }
      later(row, pick.chosen);
    } }];
    if (row.reminder_id) actions.push({ label: "Bring it back now", fn: function () { bringBack(row); } });
    actions.push({ label: "Cancel", safe: true });
    askModal("Remind me about this", box, actions);
  }
  function crmButton(r) {
    if (r.contact_id) {
      var a = el("a", "act " + "crm", "CRM"); a.href = "/m/crm?open=" + r.contact_id;
      a.title = "Open this contact in the CRM";
      return a;
    }
    /* Opens a new contact in the CRM with the sender's name and address filled in. Nothing is saved until Save there. */
    return btn("act " + "crm", "+ CRM", "Add this sender to the CRM", function () {
      var q = new URLSearchParams();
      if (r.email) q.set("newemail", r.email);
      if (r.from && r.from.indexOf("@") < 0) q.set("newname", r.from);
      window.location.href = "/m/crm?" + q.toString();
    });
  }
  /* The bucket a row is in now (rows are unique across buckets). */
  function bucketIdOf(r) {
    for (var i = 0; i < D.buckets.length; i++) {
      for (var j = 0; j < D.buckets[i].items.length; j++) if (D.buckets[i].items[j].id === r.id) return D.buckets[i].id;
    }
    return "";
  }
  function domainOf(r) { var e = r.email || ""; var d = e.indexOf("@") > -1 ? e.split("@")[1].toLowerCase() : ""; return d.indexOf(".") > 0 ? d : ""; }
  function closeFixMenus() {
    [].forEach.call(document.querySelectorAll("#list .fix"), function (f) { if (f.parentNode) f.parentNode.removeChild(f); });
  }
  /* The Mac's "Where does it belong?" picker: every bucket except the one it is in (Needs you included), and how
     far the correction reaches: everything from this address, from this domain, or just this message. */
  function fixMenu(r, host) {
    closeNotices();
    var old = host.querySelector(".fix");
    if (old) { old.parentNode.removeChild(old); return; }
    var here = bucketIdOf(r), name = "fixscope" + r.id;
    var f = el("div", "fix on");
    f.appendChild(el("div", "fl", "Where does it belong?"));
    var fb = el("div", "fb");
    D.buckets.filter(function (b) { return b.id !== here; }).forEach(function (b) {
      var x = btn("", "", "Move to " + b.name, function () {
        var picked = f.querySelector("input[name=" + name + "]:checked");
        moveTo(r, b, picked ? picked.value : "message");
      });
      var d = el("span", "dot"); d.style.setProperty("background", b.color);
      x.appendChild(d); x.appendChild(el("span", "nm", b.short || b.name));
      fb.appendChild(x);
    });
    var nb = btn("", "", "New bucket, then move this there", function () {
      var picked = f.querySelector("input[name=" + name + "]:checked");
      var reach = picked ? picked.value : "message";
      newCategory(function (id) { moveTo(r, { id: "c" + id }, reach); });
    });
    nb.appendChild(el("span", "nm", "+ New"));
    fb.appendChild(nb);
    f.appendChild(fb);
    var fs = el("div", "fs");
    function scope(value, text, checked) {
      var l = el("label"), i = el("input");
      i.type = "radio"; i.name = name; i.value = value; i.checked = checked;
      l.appendChild(i); l.appendChild(document.createTextNode(" " + text));
      fs.appendChild(l);
    }
    var dom = domainOf(r);
    if (r.email) scope("sender", "everything from " + r.email, true);
    if (dom) scope("domain", "everything from @" + dom, false);
    scope("message", "just this message", !r.email);
    f.appendChild(fs);
    host.insertBefore(f, host.firstChild);
  }
  function moveTo(r, b, reach) {
    reach = reach || "sender";
    post("/m/api/messages/" + r.id + "/pile", { pile: b.id, reach: reach }).then(function (x) {
      var words = reach === "message" ? "This message only." :
        "Everything from " + (reach === "domain" ? "@" + domainOf(r) : r.email) + " goes here from now on.";
      toast("ok", "Moved to " + x.name, words,
        [["Undo", function () { post(x.undo).then(load).catch(failed); }]]);
      /* The picker is closed before the list is rebuilt: an open picker counts as "being edited" and would
         hold the new data back, so the row would not move until the next reload. */
      closeFixMenus();
      load();
    }).catch(failed);
  }
  /* Openings, language and greeting are the Mac's. The sign-off carries no name: the Mac's is the owner's. */
  var SCAF = [
    ["ack", "Acknowledge", "Thanks for this — received and noted.", "Dank je, ontvangen en genoteerd."],
    ["yes", "Yes, will do", "Yes, will do. I'll come back to you on this.", "Ja, doe ik. Ik kom hierop terug."],
    ["more", "Need more", "Could you send me a bit more detail before I pick this up?", "Kun je me hier wat meer details over sturen voordat ik dit oppak?"],
    ["no", "Not now", "Thanks for thinking of me. Not something I can take on right now.", "Dank voor het denken aan mij. Dit kan ik nu even niet oppakken."]
  ];
  var NL_LIST = ["het", "een", "van", "niet", "graag", "hoi", "hallo", "bedankt", "groet", "groeten", "je", "jij", "wij", "ook", "maar", "nog", "zijn",
    "heb", "hebben", "kunnen", "kun", "zou", "wel", "dus", "voor", "naar", "deze", "dit", "dat", "als", "bij", "onze", "jullie", "geachte", "beste",
    "alvast", "hartelijk", "uw", "wordt", "worden", "mvg"];
  var EN_LIST = ["the", "and", "you", "your", "for", "with", "this", "that", "have", "has", "will", "would", "from", "are", "was", "were", "our", "their",
    "about", "please", "thanks", "hi", "hello", "regards", "best", "been", "just", "know", "like", "make", "time", "when", "what", "there", "here",
    "they", "can", "could", "should", "its"];
  var NL_WORDS = new RegExp("\\b(" + NL_LIST.join("|") + ")\\b", "gi"), EN_WORDS = new RegExp("\\b(" + EN_LIST.join("|") + ")\\b", "gi");
  var REPLY_LANG = {}, RESTORE = {};
  /* Counts, English takes a tie, subject + first 400 characters only (the Mac's rule). */
  function detectLang(r, text) {
    var t = (r.subject || "") + " " + String(text || r.preview || "").slice(0, 400);
    var nl = (t.match(NL_WORDS) || []).length, en = (t.match(EN_WORDS) || []).length;
    return (nl > en && nl >= 2) ? "nl" : "en";
  }
  function firstName(r) {
    var raw = (r.from || "").trim();
    if (!raw || raw.indexOf("@") > -1) return "";
    var f = raw.split(/[\s,]+/)[0];
    return /^[A-Za-zÀ-ÿ'\-]{2,}$/.test(f) ? f : "";
  }
  function scaffoldText(r, id, lang) {
    var sign = (lang === "nl" ? "Groet," : "Thanks,") + (r.signoff ? "\n" + r.signoff : "");
    var s = SCAF.filter(function (x) { return x[0] === id; })[0];
    if (!s) return "";
    var nm = firstName(r);
    var greet = lang === "nl" ? (nm ? "Hallo " + nm + "," : "Hallo,") : (nm ? "Hi " + nm + "," : "Hi,");
    return greet + "\n\n" + (lang === "nl" ? s[3] : s[2]) + "\n\n" + sign;
  }
  function grow(box) { box.style.setProperty("height", "auto"); box.style.setProperty("height", Math.min(box.scrollHeight + 2, 420) + "px"); }
  /* The reply box is a plain form: Review posts to the existing review page (then confirm=yes and the undo window).
     Draft a reply only puts text in the box (invariant 12: on a press, off until switched on, never sent). */
  function replyBox(r, host, info, text, whole) {
    host.textContent = "";
    if (!info) return;
    var f = el("form", "reply");
    f.method = "post"; f.action = "/messages/" + r.id + "/reply/review";
    f.addEventListener("click", function (e) { e.stopPropagation(); });
    var tok = el("input"); tok.type = "hidden"; tok.name = "csrf_token"; tok.value = csrf; f.appendChild(tok);
    f.appendChild(el("div", "rlbl", "Your reply"));
    var ta = el("textarea", "rtext");
    ta.name = "body"; ta.rows = 4; ta.setAttribute("spellcheck", "true"); ta.setAttribute("aria-label", "Your reply");
    ta.placeholder = "Write a reply, or pick an opening above.";
    ta.addEventListener("input", function () { grow(ta); });
    var twoLangs = info.switch !== false;      /* simple start b7: a newer account has English openings until it sets a second language */
    var lang = function () { return !twoLangs ? "en" : (REPLY_LANG[r.id] || detectLang(r, text)); };
    var note = el("div", "rnote");
    var sc = el("div", "rscaf");
    SCAF.forEach(function (x) {
      sc.appendChild(btn("act", x[1], "The standard opening, in the language set on the right.", function () {
        var t = scaffoldText(r, x[0], lang());
        var put = function () { ta.value = t; ta.setAttribute("data-scaf", t.trim()); ta.setAttribute("data-scafid", x[0]); grow(ta); ta.focus(); };
        /* Only an untouched box is replaced without asking: something you typed is never overwritten silently. */
        if (ta.value.trim() && ta.value.trim() !== ta.getAttribute("data-scaf")) {
          askModal("Replace what you have written?", para("The reply box already has text in it that you typed."),
            [{ label: "Replace it", cls: "danger", fn: put }, { label: "Keep it", safe: true }]);
          return;
        }
        put();
      }));
    });
    var drafter = !(info && info.ai) ? null : btn("act drafter", "Draft a reply", "Read this message and write a reply to edit. Sends this one message, with private details taken out, to the AI chosen in Settings. Nothing is sent as an email until you review it.",
      function () {
        drafter.disabled = true; drafter.textContent = "Drafting…";
        note.className = "rnote on"; note.textContent = "Reading the message and writing a reply. A few seconds.";
        post("/m/api/messages/" + r.id + "/ai-draft").then(function (d) {
          if (d.error) { note.className = "rnote bad"; note.textContent = d.error; toast("bad", "No draft", d.error); return; }
          var said = d.note + (d.limit ? " " + d.used + " of " + d.limit + " drafts used this month." : "");
          var place = function () {
            ta.value = d.body; ta.setAttribute("data-scaf", d.body.trim()); ta.removeAttribute("data-scafid");   /* a flip must not rewrite a draft */
            grow(ta); ta.focus();
            note.className = "rnote on"; note.textContent = said;
          };
          if (ta.value.trim() && ta.value.trim() !== ta.getAttribute("data-scaf")) {
            askModal("Replace what you have written?", para("The reply box already has text in it that you typed."),
              [{ label: "Replace it", cls: "danger", fn: place },
               { label: "Keep it", safe: true, fn: function () { note.className = "rnote on"; note.textContent = "Draft discarded \u2014 your text is untouched. " + said; } }]);
            return;
          }
          place();
        }).catch(function () {
          note.className = "rnote bad"; note.textContent = "Could not write a draft right now."; toast("bad", "No draft", "Could not write a draft right now.");
        }).then(function () { drafter.disabled = false; drafter.textContent = "Draft a reply"; });
      });
    if (drafter) sc.appendChild(drafter);
    if (drafter) {                      /* slice 65: the draft button's help line */
      var aihelp = el("a", "rhelp", "How Mailroom uses AI");
      aihelp.href = "/help/ai";
      sc.appendChild(aihelp);
    }
    var side = el("span", "rside");
    side.appendChild(btn("act rcopy", "Copy text", "Put the text of this reply on the clipboard", function () {
      if (!ta.value.trim()) return;
      var ok = function () { toast("ok", "Copied", "The reply is on your clipboard."); };
      var bad = function () { toast("bad", "Could not copy", "This browser refused clipboard access. Select the text and copy it by hand."); };
      try { navigator.clipboard.writeText(ta.value).then(ok, bad); } catch (e) { bad(); }
    }));
    var flip = btn("act rlang", lang() === "nl" ? "Dutch" : "English", "The language the openings are written in. Press to switch.", function () {
      REPLY_LANG[r.id] = lang() === "nl" ? "en" : "nl";
      flip.textContent = lang() === "nl" ? "Dutch" : "English";
      var id = ta.getAttribute("data-scafid");
      if (id && ta.value.trim() === ta.getAttribute("data-scaf")) {      /* an untouched opening changes language */
        var t = scaffoldText(r, id, lang()); ta.value = t; ta.setAttribute("data-scaf", t.trim()); grow(ta);
      }
    });
    if (twoLangs) side.appendChild(flip);
    sc.appendChild(side);
    f.appendChild(sc);
    if (info.cc && info.cc.length) {
      var cc = el("div", "rcc");
      cc.appendChild(el("span", "rcclbl", "Cc"));
      info.cc.forEach(function (a) {
        var l = el("label", "rccp keep");
        var cb = el("input"); cb.type = "checkbox"; cb.name = "cc"; cb.value = a; cb.checked = true;
        cb.addEventListener("change", function () { l.classList.toggle("keep", cb.checked); });
        var nm = "";
        ((whole && whole.recipients) ? whole.recipients.to.concat(whole.recipients.cc) : []).forEach(function (p) { if (p.email.toLowerCase() === a.toLowerCase() && p.name) nm = p.name; });
        l.title = a;
        l.appendChild(cb); l.appendChild(el("span", "", nm || a));
        cc.appendChild(l);
      });
      f.appendChild(cc);
    }
    if (!info.can_send) {                      /* the reason, in view (a phone has no hover text) */
      var nosend = el("p", "rnote bad", "This mailbox cannot send yet. Add the outgoing server.");
      nosend.setAttribute("role", "status");
      f.appendChild(nosend);
    }
    f.appendChild(note);
    f.appendChild(ta);
    ta.addEventListener("keydown", function (e) {
      if ((e.key !== "k" && e.key !== "K") || !(e.metaKey || e.ctrlKey)) return;
      e.preventDefault(); askLink(ta);
    });
    var ra = el("div", "ractions");
    var send = el("button", "act send", "Send"); send.type = "submit";
    send.title = "Shows you the whole message first. Nothing is sent until you confirm.";
    if (!info.can_send) { send.disabled = true; send.title = "This mailbox has no outgoing (SMTP) server set up."; }
    ra.appendChild(send);
    var rto = el("span", "rto"); rto.appendChild(document.createTextNode("Reply from " + info.from));
    rto.appendChild(el("br")); rto.appendChild(document.createTextNode("to " + (info.to || []).join(", ")));
    ra.appendChild(rto);
    f.appendChild(ra);
    host.appendChild(f);
    var back = RESTORE[r.id];                 /* after Undo send the words are back in the box */
    if (back) {
      delete RESTORE[r.id];
      ta.value = back.body; ta.setAttribute("data-scaf", "");
      [].forEach.call(f.querySelectorAll("input[name=cc]"), function (cb) {
        cb.checked = back.cc.indexOf(cb.value) > -1; cb.parentNode.classList.toggle("keep", cb.checked);
      });
      grow(ta); ta.focus();
    }
    /* Send stays on the Digest: the page shows the whole message in the Mac's dialog, then a countdown notice with
       Undo send and Send now. The form still posts to the review page when scripts are off. */
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var ccs = [].filter.call(f.querySelectorAll("input[name=cc]"), function (cb) { return cb.checked; }).map(function (cb) { return cb.value; });
      sendReply(r, ta.value, ccs, send);
    });
  }
  /* A link at the cursor, or around the selected words as [words](url): nobody receives that syntax, the server turns it
     into "words <url>" and the review dialog shows the result (the Mac's insertLink / askLink / render_plain). */
  function cleanUrl(u) { return String(u || "").trim().replace(/\s+/g, "%20"); }
  function insertLink(box, url) {
    if (!box || !url) return;
    var value = box.value, at = typeof box.selectionStart === "number" ? box.selectionStart : value.length;
    var end = typeof box.selectionEnd === "number" ? box.selectionEnd : at;
    var before = value.slice(0, at), after = value.slice(end), raw = value.slice(at, end), picked = raw.trim(), piece;
    if (picked) {
      piece = raw.match(/^\s*/)[0] + "[" + picked.replace(/[\[\]]/g, "") + "](" + cleanUrl(url) + ")" + raw.match(/\s*$/)[0];
    } else {
      piece = (!before || /\s$/.test(before) ? "" : " ") + url + (!after || /^\s/.test(after) ? "" : " ");
    }
    box.value = before + piece + after;
    var caret = (before + piece).length;
    box.focus();
    try { box.setSelectionRange(caret, caret); } catch (e) { /* not selectable */ }
    grow(box);
  }
  function askLink(box) {
    var at = box.selectionStart, end = box.selectionEnd, picked = box.value.slice(at, end).trim();
    var body = el("div", "");
    var p = para("", "");
    if (picked) { p.appendChild(document.createTextNode("The words ")); p.appendChild(el("b", "", picked)); p.appendChild(document.createTextNode(" will be followed by the address.")); }
    else p.textContent = "The address goes in where the cursor is.";
    body.appendChild(p);
    var inp = el("input", "mlink"); inp.type = "url"; inp.placeholder = "https://"; inp.autocomplete = "off"; inp.spellcheck = false;
    inp.setAttribute("aria-label", "Link address");
    inp.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); var go = document.querySelector("#mFoot .btn.primary"); if (go) go.click(); }
    });
    body.appendChild(inp);
    body.appendChild(para("Replies are plain text, so the words cannot themselves become clickable \u2014 the address goes in beside them, which every mail app turns into a link.", "hint dlghint"));
    askModal("Add a link", body, [
      { label: "Add it", cls: "primary", fn: function () {
        var url = cleanUrl(inp.value);
        if (!url) return;
        if (!/^[a-z][a-z0-9+.-]*:/i.test(url)) url = "https://" + url;       /* typed without a scheme: assume https */
        try { box.setSelectionRange(at, end); } catch (e) { /* not selectable */ }
        insertLink(box, url);
      } },
      { label: "Cancel", safe: true }]);
    setTimeout(function () { inp.focus(); }, 0);
  }
  function reopen(id) {
    var m = document.getElementById("m" + id);
    if (!m) return;
    var t = m.closest ? m.closest(".thread") : null;
    if (t) t.classList.add("unfolded");
    if (!m.classList.contains("expanded")) m.querySelector(".row").click();
    m.scrollIntoView({ block: "center" });
  }
  function sendReply(r, body, ccs, sendBtn) {
    if (!body.trim()) { askModal("Nothing to send", para("The reply is empty."), [{ label: "OK", safe: true }]); return; }
    sendBtn.disabled = true;
    postJ("/m/api/messages/" + r.id + "/reply/review", { body: body, cc: ccs }).then(function (x) {
      sendBtn.disabled = false;
      if (!x.ok) { askModal("Not ready to send", para(x.error || "That did not work. Your reply is still in the box."), [{ label: "OK", safe: true }]); return; }
      var box = el("div", "rvw"), kv = el("dl", "kv");
      [["to", x.to.join(", ")], ["cc", x.cc.join(", ")], ["from", x.from], ["subject", x.subject]].forEach(function (p) {
        if (!p[1]) return;
        kv.appendChild(el("dt", "", p[0])); kv.appendChild(el("dd", "", p[1]));
      });
      box.appendChild(kv);
      box.appendChild(el("div", "rvbody", x.body));
      if (/\[[^\]\n]+\]\([^)\n]*\)/.test(body) || x.body !== body.trim())
        box.appendChild(para("Sent as the text above: each link goes in beside its words.", "hint"));
      box.appendChild(para("It goes in " + x.seconds + " seconds. Until then the notice on the left has an Undo; after that it is gone and cannot be taken back.", "hint"));
      askModal("Send this reply?", box, [
        { label: "Send it", cls: "primary", fn: function () { doSend(r, x.body, x.cc, body, ccs, sendBtn); } },
        { label: "Cancel", safe: true }]);
    }).catch(function () {
      sendBtn.disabled = false;
      toast("bad", "Not sent", "Could not reach Mailroom. Your reply is still in the box.");
    });
  }
  /* A press that never reached the server. The attempt is written to this browser BEFORE the request and removed the moment
     the server confirms; anything still there on the next load is a reply nobody knows the fate of, shown with the words
     handed back. Your own unsent words, in your own browser, gone as soon as the send is confirmed. */
  var ATTEMPT_KEY = "mailroom.sendattempts.v1";
  function readAttempts() { try { return JSON.parse(localStorage.getItem(ATTEMPT_KEY) || "[]") || []; } catch (e) { return []; } }
  function writeAttempts(list) { try { localStorage.setItem(ATTEMPT_KEY, JSON.stringify(list.slice(-20))); } catch (e) { /* storage refused: never block a send */ } }
  function noteAttempt(r, text, cc) {
    var id = "a" + Date.now().toString(36) + Math.random().toString(36).slice(2, 7), list = readAttempts();
    list.push({ id: id, rowId: r.id, to: r.email || "", account: r.mailbox || "", subject: r.subject || "", cc: cc || [], text: text, at: new Date().toISOString() });
    writeAttempts(list);
    return id;
  }
  function clearAttempt(id) { writeAttempts(readAttempts().filter(function (a) { return a.id !== id; })); }
  function failAttempt(id, why) {
    var list = readAttempts();
    list.forEach(function (a) { if (a.id === id) a.failed = why || ""; });
    writeAttempts(list);
  }
  function showAttempt(id) {
    var a = readAttempts().filter(function (x) { return x.id === id; })[0];
    if (!a) return;
    var box = el("div", "rvw"), kv = el("dl", "kv");
    [["to", a.to], ["subject", a.subject], ["written", String(a.at || "").replace("T", " ").slice(0, 16)]].forEach(function (p) {
      kv.appendChild(el("dt", "", p[0])); kv.appendChild(el("dd", "", p[1] || ""));
    });
    box.appendChild(kv);
    box.appendChild(el("div", "rvbody", a.text || ""));
    box.appendChild(para("Select and copy it. This is the only copy: nothing on disk holds what a reply said.", "hint"));
    askModal("The reply that may not have gone", box, [{ label: "Close", safe: true }]);
  }
  /* "May not have been sent", never "was not sent": a reply queued a moment before the tab died looks the same. */
  function checkStrandedSends() {
    readAttempts().forEach(function (a) {
      toast("bad", a.failed ? "This reply was not sent" : "This reply may not have been sent",
        (a.subject ? a.subject + "\n" : "") + "To " + (a.to || "") + (a.failed ? "\n\n" + a.failed : "")
          + "\n\nYour words were kept. Check Sent, under the buckets, before sending it again.",
        [["Show the text", function () { showAttempt(a.id); }, true], ["Discard", function () { clearAttempt(a.id); }]], null, { sticky: true });
    });
  }
  var sendingNow = {};                          /* one send at a time per message: a second press does nothing */
  function doSend(r, cleanBody, cleanCc, typed, typedCc, sendBtn) {
    if (sendingNow[r.id]) return;
    sendingNow[r.id] = true;
    var label = sendBtn ? sendBtn.textContent : "";
    if (sendBtn) { sendBtn.disabled = true; sendBtn.textContent = "Sending..."; }
    function settle() {
      delete sendingNow[r.id];
      if (sendBtn) { sendBtn.disabled = false; sendBtn.textContent = label; }
    }
    var attempt = noteAttempt(r, typed, typedCc);
    /* The answer was lost (no connection, a proxy's error page): the server may have queued the reply all the same, so
       never "Not sent" here. The attempt keeps no reason, so the next load says "may not have been sent" too. */
    function unknown() {
      toast("bad", "This reply may not have been sent",
        "Mailroom did not answer. Check Sent, under the buckets, before sending it again. Your reply is still in the box.",
        [["Dismiss", function () { clearAttempt(attempt); }]], null, { sticky: true });
    }
    postJ("/m/api/messages/" + r.id + "/reply/send", { body: typed, cc: typedCc, confirm: "yes" }).then(function (x) {
      settle();
      /* only a 4xx is the server saying it took nothing */
      if (!x.ok && !(x.status >= 400 && x.status < 500)) { unknown(); return; }
      if (!x.ok) {
        failAttempt(attempt, x.error || "");
        toast("bad", "Not sent", (x.error || "That did not work.") + "\n\nYour reply is still in the box.",
          [["Dismiss", function () { clearAttempt(attempt); }]], null, { sticky: true });
        return;
      }
      clearAttempt(attempt);
      if (x.demo) { toast("ok", "Nothing was sent", "This is the demo: a reply goes nowhere."); return; }
      /* Handled straight away, like the Mac: if you undo, the message and your words come back. */
      doneIds[r.id] = true; render();
      var secs = x.seconds;
      toast("ok", "Sending to " + (x.to[0] || ""), "", [
        ["Undo send", function () { undoSend(r, x, typed, typedCc); }],
        ["Send now", function () { sendNow(r, x); }]], null,
        { ms: (secs + 6) * 1000, countdown: secs,
          countdownText: function (n) { return "From " + x.from + "\n" + x.subject + "\nGoes in " + n + (n === 1 ? " second." : " seconds."); },
          countdownDone: "It goes out now. Sent, under the buckets, shows what happened." });
    }).catch(function () {
      settle();
      unknown();
    });
  }
  function undoSend(r, x, body, ccs) {
    postJ(x.undo).then(function (u) {
      if (!u.ok) { toast("bad", "Too late", "It has already gone out. Sent, under the buckets, shows it."); return; }
      delete doneIds[r.id]; RESTORE[r.id] = { body: body, cc: ccs };
      load().then(function () { reopen(r.id); });
      toast("ok", "Not sent", "Pulled back. Your reply is in the box again.");
    }).catch(failed);
  }
  function sendNow(r, x) {
    postJ(x.send_now).then(function (u) {
      if (!u.ok) { toast("warn", "Not sent now", "It was already on its way. Sent, under the buckets, shows what happened."); return; }
      toast("ok", "Sending", "It is being handed to your mail server now.");
    }).catch(failed);
  }
  /* The sender's address beside the name on the line you see before opening: a display name alone
     ("Forms Response Receipts", your own name on a forwarded mail) does not say who wrote. */
  function senderAddr(top, r) {
    var a = (r.email || "").trim();
    if (!a || a.toLowerCase() === String(r.from || "").trim().toLowerCase()) return;
    var s = el("span", "addr", a);
    s.title = "Sent from " + a;
    top.appendChild(s);
  }
  function card(r) {
    var m = el("div", "msg" + (r.waiting || r.back ? " hot" : "") + (isDone(r) ? " done" : ""));
    m.id = "m" + r.id;
    var row = el("div", "row");
    row.appendChild(el("div", "av", r.initials));
    var mid = el("div", "mid");
    var top = el("div", "top");
    top.appendChild(el("span", "who", r.from));
    senderAddr(top, r);
    if (r.unread) top.appendChild(tag("unread", "unread"));
    top.appendChild(tag("acct", r.mailbox));
    var waitingOff = r.reminder_id && !r.back && r.remind_date;
    if (waitingOff) {
      var tl = tag("later", "until " + remindShort(r.remind_date));
      tl.title = "Put off on " + (r.remind_at || "") + ". Only a search shows it before then."; top.appendChild(tl);
    } else if (r.back) {
      var tb = tag("back", "back");
      tb.title = r.remind_date ? "You put this off on " + (r.remind_at || "") + " until " + remindDateText(r.remind_date) + ". This is it coming back." : "";
      top.appendChild(tb);
    }
    top.appendChild(el("span", "when", when(r)));
    mid.appendChild(top);
    mid.appendChild(el("div", "subj", r.subject));
    mid.appendChild(el("div", "snip", r.preview));
    row.appendChild(mid);

    var acts = el("div", "acts");
    acts.addEventListener("click", function (e) { e.stopPropagation(); });
    acts.appendChild(crmButton(r));
    var mail = el("a", "act mail", "Mail"); mail.href = "/messages/" + r.id;
    mail.title = "Open this message on its own page"; acts.appendChild(mail);
    acts.appendChild(btn("act later" + (waitingOff ? " on" : ""), waitingOff ? "Until " + remindShort(r.remind_date) : "Remind me",
      waitingOff ? "Back on " + remindDateText(r.remind_date) + " \u2014 press to change it or bring it back now"
        : "Take this out of the digest until a morning you pick. It comes back in the same place.",
      function () { remindSheet(r); }));
    acts.appendChild(btn("act track", "+ Opp", "Make an opp of this — a piece of work that might happen — on the Pipeline board", function () { track(r); }));
    if (r.bucket === "events" && !calSkipped(r) && !D.demo) {
      acts.appendChild(btn("act cal", "Calendar", "Put this in your calendar: you check the date, then save a calendar file",
        function () { calendarOpen(r); }));
    }
    acts.appendChild(btn("act rebucket", "Wrong bucket?", "Move this to another bucket, so Mailroom learns where this sender belongs",
      function () { fixMenu(r, fixHost); }));
    acts.appendChild(btn("act tick", "Handled", "Done: it leaves your digest. Your mailbox is not changed.",
      function () { markDone([r.id], r.id); }));
    row.appendChild(acts);
    m.appendChild(row);
    var fixHost = el("div", "fixhost");
    m.appendChild(fixHost);

    var body = el("div", "body");
    var mb = el("div", "mbody");
    var pre = el("pre", "txt", "");
    mb.appendChild(pre);
    var trackBtn = acts.querySelector(".act.track");
    body.appendChild(mb);
    var rep = el("div", "");
    body.appendChild(rep);
    m.appendChild(body);

    row.addEventListener("click", function () { toggle(m, r, pre, rep, mb, trackBtn); });
    return m;
  }
  /* Inside an opened message, as the Mac has it: the sender's CRM block, who it was addressed to (you shown as "you"),
     the text, then the address and why it is filed where it is. Built with textContent only. */
  function openedExtras(mb, pre, d, trackBtn, r) {
    var day = function (v) { return String(v || "").slice(0, 10); };
    var c = d.crm;
    if (c) {
      var head = c.name || c.company || c.role, rest = [c.role, c.company].filter(function (v) { return v && v !== head; });
      var blk = el("div", "crmblock"), any = false;
      if (head) {
        var id = el("div", "crm-id"); id.appendChild(el("b", "", head));
        if (rest.length) { id.appendChild(document.createTextNode(" ")); id.appendChild(el("span", "crm-sub", rest.join(" · "))); }
        blk.appendChild(id); any = true;
      }
      if (c.first_seen || c.last_seen) { blk.appendChild(el("div", "crm-span", (day(c.first_seen) || "?") + " → " + (day(c.last_seen) || "?"))); any = true; }
      if (c.note) { blk.appendChild(el("div", "crm-note", c.note)); any = true; }
      if (any) mb.insertBefore(blk, pre);
    }
    var rc = d.recipients || {}, me = String(d.account_address || "").toLowerCase(), line = el("div", "rcpt"), parts = 0;
    [["To", rc.to], ["Cc", rc.cc]].forEach(function (g) {
      if (!(g[1] || []).length) return;
      if (parts++) line.appendChild(document.createTextNode(" · "));
      line.appendChild(el("b", "", g[0]));
      g[1].forEach(function (p, n) {
        if (n) line.appendChild(document.createTextNode(", "));
        var you = p.email.toLowerCase() === me, sp = el("span", you ? "you" : "", you ? "you" : (p.name || p.email));
        sp.title = p.email; line.appendChild(sp);
      });
    });
    if (parts) mb.insertBefore(line, pre);
    var f = d.filed || r.filed;                /* b13: the Digest rows carry it */
    mb.appendChild(el("div", "meta", (d.email || r.email || "") + (f ? " · filed here because " + f.reason : "")));
    if (d.opp && trackBtn) {
      trackBtn.textContent = "Opp ✓"; trackBtn.classList.add("on");
      trackBtn.title = "On the Pipeline board as " + d.opp.title;
      r.opp_url = d.opp_url;
    }
  }
  /* A long message becomes a frame: banner on top, reply and Send pinned at the bottom, the mail scrolling between
     (the Mac's fitOpen). Measured with the body shown and `tall` off; re-measured when the text arrives and on resize. */
  function frameChrome() {
    var v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--frame-chrome"));
    return v || 116;
  }
  function fitOpen(m) {
    m.classList.remove("tall");
    if (m.classList.contains("expanded") && m.scrollHeight > window.innerHeight - frameChrome()) m.classList.add("tall");
  }
  var fitTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(fitTimer);
    fitTimer = setTimeout(function () { Array.prototype.forEach.call(document.querySelectorAll(".msg.expanded"), fitOpen); }, 150);
  });
  function toggle(m, r, pre, rep, mb, trackBtn) {
    var open = m.classList.toggle("expanded");
    if (open) fitOpen(m); else m.classList.remove("tall");
    /* 'start' with the scroll margin above, so the banner lands under the sticky header, not behind it. */
    if (open) { try { m.scrollIntoView({ block: "start", behavior: "smooth" }); } catch (e) { /* old browser */ } }
    if (open && !pre.getAttribute("data-loaded")) {
      pre.textContent = "Loading…";
      fetch("/m/api/messages/" + r.id + "?filed=row", { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (x) { if (!x.ok) throw new Error("http"); return x.json(); })
        .then(function (d) {
          if (d.error || !d.text) pre.textContent = d.error || "No plain-text body."; else linkify(pre, d.text);
          if (fullWhen(r) && !mb.querySelector(".mdate")) mb.insertBefore(el("div", "mdate", fullWhen(r)), pre);
          pre.setAttribute("data-loaded", "1");
          r.signoff = d.signoff || "";
          openedExtras(mb, pre, d, trackBtn, r);
          replyBox(r, rep, d.reply, d.text, d);
          fitOpen(m);
        })
        .catch(function () { pre.textContent = "Could not read this message right now."; });
    }
  }

  /* ---- threads ---- */
  function groups(items) {
    var map = {}, order = [];
    items.forEach(function (r) {
      if (!map[r.thread]) { map[r.thread] = []; order.push(r.thread); }
      map[r.thread].push(r);
    });
    return order.map(function (k) { return map[k]; });
  }
  function thread(g) {
    if (g.length === 1) return card(g[0]);
    var head = g[0];
    var t = el("div", "thread");
    var th = el("div", "thead");
    th.appendChild(el("div", "av", head.initials));
    var mid = el("div", "mid");
    var top = el("div", "top");
    top.appendChild(el("span", "who", head.from));
    senderAddr(top, head);
    top.appendChild(tag("count", g.length + " messages"));
    var senders = {}; g.forEach(function (r) { senders[(r.from || "").toLowerCase()] = 1; });
    var n = Object.keys(senders).length;
    if (n > 1) top.appendChild(tag("", "+" + (n - 1) + " other" + (n === 2 ? "" : "s")));
    var unread = g.filter(function (r) { return r.unread; }).length;
    if (unread) top.appendChild(tag("unread", unread + " unread"));
    top.appendChild(el("span", "when", when(head)));
    mid.appendChild(top);
    mid.appendChild(el("div", "subj", head.subject));
    mid.appendChild(el("div", "snip", head.preview));
    th.appendChild(mid);
    var acts = el("div", "acts");
    acts.addEventListener("click", function (e) { e.stopPropagation(); });
    if (n <= 1) acts.appendChild(crmButton(head));
    acts.appendChild(btn("act tick", "All handled", "Mark the whole thread handled. Your mailbox is not changed.",
      function () { markDone(g.map(function (r) { return r.id; }), head.id); }));
    th.appendChild(acts);
    th.addEventListener("click", function () { t.classList.toggle("unfolded"); });
    t.appendChild(th);
    var tm = el("div", "tmsgs" + (n <= 1 ? " onesender" : ""));
    g.forEach(function (r) { tm.appendChild(card(r)); });
    t.appendChild(tm);
    return t;
  }

  /* The Getting started card (a1) sits below the Needs you people, never above them (persona report, 20 Dec 2026). */
  var startCard = document.querySelector(".start-card");
  var chipCard = document.querySelector(".chipin-card");
  function placeStartCard(list) {
    var nb = document.getElementById("b-needsyou");
    var after = nb ? nb.nextSibling : list.firstChild;
    if (startCard) { list.insertBefore(startCard, nb ? nb.nextSibling : list.firstChild); after = startCard.nextSibling; }
    if (chipCard) list.insertBefore(chipCard, after);       /* the chip-in note: small, under the Needs you people */
  }
  /* "Chip in" and "Not now" both hide the note for 60 days; it goes at once, the press is sent in the background. */
  if (chipCard) {
    var hideChip = function () {
      var body = new URLSearchParams({ csrf_token: csrf });
      fetch("/donate/hide", { method: "POST", body: body, headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })["catch"](function () {});
      if (chipCard.parentNode) chipCard.parentNode.removeChild(chipCard);
    };
    var chipLink = chipCard.querySelector("[data-chipin]");
    if (chipLink) chipLink.addEventListener("click", function () { setTimeout(hideChip, 0); });
    var notNow = chipCard.querySelector("[data-chipin-hide]");
    if (notNow) notNow.addEventListener("click", function (e) { e.preventDefault(); hideChip(); });
  }
  function buckets() {
    var list = document.getElementById("list");
    list.textContent = "";
    var any = false;
    D.buckets.forEach(function (b) {
      if (off[b.id]) return;
      var items = shownRows(b.items);
      if (!items.length) return;
      any = true;
      var s = el("section", "bucket"); s.id = "b-" + b.id;
      var h = el("div", "bhead");
      h.style.setProperty("--bc", b.color);
      h.appendChild(el("span", "bdot"));
      h.appendChild(el("h2", "", b.name));
      h.appendChild(el("span", "n", String(items.length)));
      h.appendChild(btn("btop", "top ↑", "Back to the top of the page", function () { window.scrollTo({ top: 0, behavior: "smooth" }); }));
      s.appendChild(h);
      s.appendChild(el("div", "bnote", b.note));
      items.forEach(function (r) { r.bucket = b.id; });
      groups(items).forEach(function (g) { s.appendChild(thread(g)); });
      list.appendChild(s);
    });
    placeStartCard(list);
    var lh = query ? laterHits() : [];
    if (lh.length) {                       /* a search also finds what you put off; Remind me there offers Bring it back now */
      any = true;
      var ls = el("section", "bucket"); ls.id = "b-later";
      var lhh = el("div", "bhead");
      lhh.appendChild(el("span", "bdot")); lhh.appendChild(el("h2", "", "Put off until later")); lhh.appendChild(el("span", "n", String(lh.length)));
      ls.appendChild(lhh);
      lh.forEach(function (r) { ls.appendChild(card(r)); });
      list.appendChild(ls);
    }
    if (!any && !query && D.first_sync && D.first_sync.length) {
      var rd = el("p", "empty", "Reading your mail: starting now. Mailroom reads your newest mail first, usually within a minute. This page refreshes by itself.");
      rd.setAttribute("role", "status");
      list.appendChild(rd);
    } else if (!any) {
      var anyLive = false;
      D.buckets.forEach(function (b) { if (live(b.items).length) anyLive = true; });
      list.appendChild(el("p", "empty", !D.mailboxes ? "" : query ? "Nothing matches that search."
        : anyLive ? "Every bucket is hidden." : !D.total ? "" : "Everything is handled. Nothing is waiting on you."));
    }
  }

  function openIds() {
    var s = {};
    [].forEach.call(document.querySelectorAll(".thread.unfolded"), function (t) {
      var m = t.querySelector(".msg"); if (m) s[m.id] = 1;
    });
    return s;
  }
  /* A reply the mail server refused stays here until Try again or Delete: it is drawn from what the server holds,
     not from a one-time message. Try again only opens the reply box with the words filled in. */
  function failedReplies() {
    var host = document.getElementById("failed");
    if (!host) return;
    host.textContent = "";
    ((D && D.failed_replies) || []).forEach(function (f) {
      var c = el("div", "failedreply"); c.setAttribute("role", "alert");
      c.appendChild(el("div", "ft", "Your reply was not sent"));
      c.appendChild(el("div", "fx", "To " + f.to.join(", ") + (f.subject ? " about \u201c" + f.subject + "\u201d" : "") + ". " + f.reason +
        " Your words are saved until you send them or delete them, for 7 days at most."));
      var a = el("div", "tact");
      if (f.can_retry) { var r = el("a", "tbtn", "Try again"); r.href = "/outbox/" + f.id + "/retry"; a.appendChild(r); }
      else a.appendChild(el("a", "tbtn", "Show my words")).href = "/outbox/" + f.id + "/retry";
      a.appendChild(btn("tbtn", "Delete", "Delete the saved words", function (ev) {
        ev.target.disabled = true;
        post("/outbox/" + f.id + "/discard").then(function () { load(); }).catch(function () { ev.target.disabled = false; failed(); });
      }));
      c.appendChild(a);
      host.appendChild(c);
    });
  }
  function render() {
    if (!D) return;                                /* a search typed before the first load finished */
    var was = openIds();
    failedReplies();
    header(); pills(); buckets();
    syncHeaderOffset(); scheduleStuck();
    [].forEach.call(document.querySelectorAll(".thread"), function (t) {
      var m = t.querySelector(".msg");
      if (m && was[m.id]) t.classList.add("unfolded");
    });
  }
  var stuckPending = false;
  function syncHeaderOffset() {
    var h = document.querySelector("header");
    if (h) document.documentElement.style.setProperty("--hdr", h.getBoundingClientRect().height + "px");
  }
  function markStuck() {
    stuckPending = false;
    var offset = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--hdr")) || 54;
    [].forEach.call(document.querySelectorAll("#list .bhead"), function (e) {
      e.classList.toggle("stuck", e.getBoundingClientRect().top <= offset + 1);
    });
  }
  function scheduleStuck() { if (!stuckPending) { stuckPending = true; requestAnimationFrame(markStuck); } }
  window.addEventListener("scroll", scheduleStuck, { passive: true });
  window.addEventListener("resize", function () { syncHeaderOffset(); scheduleStuck(); });
  window.addEventListener("load", syncHeaderOffset);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(syncHeaderOffset);
  var mq = document.getElementById("mq");
  if (mq) mq.addEventListener("input", function () { query = mq.value.trim().toLowerCase(); render(); });
  var fb = document.getElementById("fetchBtn");
  /* The Mac's Fetch new mail: the button reads Fetching... until it is done, then "Fetched. New mail is in and the
     page was updated." Here the worker does the reading, so the page looks again every 3 seconds (up to 3 minutes)
     until no mailbox is waiting, and shows what arrived without a reload. */
  function fetchDone(ok) {
    fb.disabled = false; fb.textContent = "Fetch new mail";
    var bad = (D && D.problems) || [];
    if (ok && bad.length) toast("bad", "Could not fetch", bad.map(function (p) { return p.label + ": " + (p.error || "did not fetch"); }).join("\n"), null, null, { sticky: true });
    else if (ok) toast("ok", "Fetched", "New mail is in and the page was updated.");
    else toast("warn", "Still checking", "Your mailboxes are slow to answer. The page updates by itself when they are read.");
  }
  function fetchWait(tries) {
    fetch("/m/api/digest/status", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http"); return r.json(); })
      .then(function (d) {
        if (d.checking && tries < 60) { setTimeout(function () { fetchWait(tries + 1); }, 3000); return; }
        if (d.checking) { fetchDone(false); return; }
        load().then(function () { fetchDone(true); });
      })
      .catch(function () { fb.disabled = false; fb.textContent = "Fetch new mail"; failed(); });
  }
  if (fb) fb.addEventListener("click", function () {
    fb.disabled = true; fb.textContent = "Fetching\u2026";
    post("/m/api/fetch").then(function (r) {
      if (!r.mailboxes) { fb.disabled = false; fb.textContent = "Fetch new mail"; toast("warn", "No mailbox yet", "Add a mailbox first. Mailroom then reads your mail by itself."); return; }
      setTimeout(function () { fetchWait(0); }, 2000);
    }).catch(function () { fb.disabled = false; fb.textContent = "Fetch new mail"; failed(); });
  });
  load();
  checkStrandedSends();
})();
