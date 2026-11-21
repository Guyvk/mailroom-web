/* Digest view (carbon copy of the Mac page), step 38b: buckets, threads that fold, message cards.
   Everything is built with textContent (CSP: no inline script, no innerHTML from mail). */
(function () {
  "use strict";
  var csrf = document.body.getAttribute("data-csrf") || "";
  var D = null, off = {}, doneIds = {}, toastN = 0, query = "";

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
  function post(url, data) {
    var body = new URLSearchParams(data || {});
    body.set("csrf_token", csrf);
    return fetch(url, { method: "POST", credentials: "same-origin", body: body,
      headers: { Accept: "application/json" } }).then(function (r) {
      if (!r.ok) throw new Error("http " + r.status);
      return r.json();
    });
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  /* The Mac's date wording (today 14:05 / yesterday / Thu / 13 Nov / 13 Nov 2025), in the user's time zone. */
  function when(r) {
    if (!r.date) return "";
    var t = window.MrDates ? MrDates.fmt(r.date, true) : "";
    return t && t !== r.date ? t : (r.day ? r.day + " " + r.time : "");
  }

  /* ---- toasts (left column, like the Mac) ---- */
  function toast(kind, title, text, actions, node) {
    var host = document.getElementById("toasts");
    var t = el("div", "toast " + kind);
    var tt = el("div", "tt", title);
    var x = btn("tclose", "×", "Dismiss", function () { drop(); });
    x.setAttribute("aria-label", "Dismiss");
    tt.appendChild(x);
    t.appendChild(tt);
    if (text) t.appendChild(el("div", "tx", text));
    if (node) t.appendChild(node);
    if (actions && actions.length) {
      var a = el("div", "tact");
      actions.forEach(function (ac) { a.appendChild(btn("tbtn", ac[0], "", function () { ac[1](); drop(); })); });
      t.appendChild(a);
    }
    function drop() {
      t.classList.add("out");
      setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200);
    }
    host.appendChild(t);
    toastN++;
    setTimeout(drop, kind.indexOf("bad") > -1 ? 12000 : kind.indexOf("warn") > -1 ? 20000 : 8000);
  }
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
  function load() {
    /* The old pages' undo bar (?rule= / ?later= / ?pile=) comes back from the server as a toast. */
    var qs = first ? window.location.search : "";
    return fetch("/m/api/digest" + qs, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http"); return r.json(); })
      .then(function (d) {
        D = d;
        /* A re-render rebuilds every card, so it never happens while someone is typing or has an open
           reply, draft, sheet or form: the new data is kept and shown when the editor is closed. */
        if (editing() && !first) pendingRender = true; else { pendingRender = false; render(); }
        if (first) { first = false; startToasts(d); }
        /* First sync still running: look again every 5 seconds until it is done. */
        if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
        if (d.first_sync && d.first_sync.length) pollTimer = setTimeout(function () { pollTimer = null; load(); }, 5000);
        else if (pendingRender) pollTimer = setTimeout(function () { pollTimer = null; if (!editing()) { pendingRender = false; render(); } else load(); }, 5000);
      })
      .catch(function () { document.getElementById("lede").textContent = "Could not load. Reload the page."; });
  }
  /* The Mac's reminder and warning toasts, shown once when the page opens: an undo bar left by the
     change that sent you here, mail that is back today, project next steps due, mailboxes that
     could not be read. Nothing here is about mail content except what is already on the page. */
  function startToasts(d) {
    if (window.history && history.replaceState && window.location.search) history.replaceState(null, "", "/m/today");
    if (d.replies_off) {
      toast("warn", "Connected", "Replies are off for now: the outgoing (sending) server did not accept the login. Reading your mail works. Fix it under Settings, Mailboxes.");
    }
    if (d.note) {
      toast("ok", "Done", d.note.text, [["Undo", function () {
        post(d.note.action).then(function () { load(); }).catch(failed);
      }]]);
    }
    var back = d.back.length;
    if (back) toast("warn", "Back today", back + (back === 1 ? " message you put off is" : " messages you put off are") + " back in the digest.");
    if (d.next_due && d.next_due.length) {
      var t = el("div", "tx");
      d.next_due.slice(0, 3).forEach(function (p, i) {
        if (i) t.appendChild(document.createElement("br"));
        var a = el("a", "", p.title + " \u2014 " + p.next_step + " (" + p.due + ")"); a.href = "/m/pipeline?opp=" + p.id;
        t.appendChild(a);
      });
      toast("warn", "Next steps due", "", null, t);
    }
    (d.problems || []).forEach(function (b) {
      toast("warn bad", b.label + " could not be read", b.error + " Fix it under Settings, Mailboxes.");
    });
  }
  function matches(r) {
    if (!query) return true;
    return [r.from, r.subject, r.preview, r.mailbox].some(function (v) {
      return String(v || "").toLowerCase().indexOf(query) > -1;
    });
  }
  function laterHits() { return (D.later_items || []).filter(matches); }
  function live(items) { return items.filter(function (r) { return !doneIds[r.id] && matches(r); }); }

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
    if (lv.length) {
      bold(lede, need + (need === 1 ? " thread needs" : " threads need") + " you.");
      lede.appendChild(document.createTextNode(" " + unread + " unread in what you are showing."));
    } else if (D.later) {
      bold(lede, "Nothing waiting.");
      lede.appendChild(document.createTextNode(" " + (D.total) + " handled, " + D.later + " put off until later."));
    } else {
      bold(lede, "Nothing left.");
      lede.appendChild(document.createTextNode(" All " + D.total + " messages are handled."));
    }
    sub.appendChild(document.createTextNode(D.total + " inbox messages across " + (D.accounts || "all") + " accounts. "));
    bold(sub, D.human + " written by a person");
    sub.appendChild(document.createTextNode(", " + (D.total - D.human) + " declare themselves as list mail."));
    if (D.later) {
      sub.appendChild(document.createTextNode(" "));
      bold(sub, D.later + " put off");
      sub.appendChild(document.createTextNode(" until a morning you picked, listed under Settings \u2192 Reminders."));
    }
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
      lbl.addEventListener("click", function () {
        var s = document.getElementById("b-" + b.id);
        if (s) s.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      p.appendChild(dot); p.appendChild(lbl);
      box.appendChild(p);
    });
    var plus = el("span", "pill add");
    var pb = btn("lbl", "+", "New category", function () { newCategory(); });
    pb.setAttribute("aria-label", "New category");
    plus.appendChild(pb);
    box.appendChild(plus);
  }

  /* ---- a new category, inline (slice 43). The typed name stays in the box when saving fails. ---- */
  var SWATCHES = ["#00e599", "#f5c563", "#a78bfa", "#6366f1", "#94a3b8", "#86efac", "#f87171", "#38bdf8", "#fb923c", "#f472b6", "#2dd4bf"];
  function newCategory(after) {
    var old = document.getElementById("catform");
    if (old) { old.parentNode.removeChild(old); if (!after) return; }
    var f = el("form", "fix on catnew"); f.id = "catform";
    f.appendChild(el("div", "fl", "A new category. It sorts mail by the rules you add in Settings \u2192 Categories."));
    var inp = el("input", "catname"); inp.type = "text"; inp.maxLength = 60; inp.placeholder = "Name, for example Clients";
    inp.setAttribute("aria-label", "Category name");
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
    var go = el("button", "act", "Add category"); go.type = "submit";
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
          toast("ok", "Category added", "\u201c" + name + "\u201d is empty until you add rules in Settings \u2192 Categories, or move a sender into it.",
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
  function markDone(ids, headId) {
    post("/m/api/messages/" + headId + "/done").then(function (r) {
      ids.forEach(function (i) { doneIds[i] = true; });
      render();
      toast("ok", "Done", "It leaves the digest. Mailroom changes nothing in your mailbox.",
        [["Undo", function () {
          post(r.undo).then(function () { ids.forEach(function (i) { delete doneIds[i]; }); load(); }).catch(failed);
        }]]);
    }).catch(failed);
  }
  function later(row, choice) {
    post("/m/api/messages/" + row.id + "/later", { choice: choice }).then(function (r) {
      doneIds[row.id] = true; render();
      toast("ok", "Back " + (window.MrDates ? MrDates.on(MrDates.fmt(r.date, false)) : "on " + r.date), "It comes back in the same place.",
        [["Undo", function () {
          post(r.undo).then(function () { delete doneIds[row.id]; load(); }).catch(failed);
        }]]);
    }).catch(failed);
  }
  function track(row) {
    post("/m/api/messages/" + row.id + "/track").then(function (r) { window.location.href = r.url; }).catch(failed);
  }

  /* ---- message card ---- */
  function tag(cls, text) { return el("span", "tag" + (cls ? " " + cls : ""), text); }
  function laterMenu(row, host) {
    var old = host.querySelector(".laterq");
    if (old) { old.parentNode.removeChild(old); return; }
    var q = el("div", "tact laterq");
    q.appendChild(btn("tbtn", "Tomorrow", "", function () { later(row, "tomorrow"); }));
    q.appendChild(btn("tbtn", "Next week", "", function () { later(row, "nextweek"); }));
    host.appendChild(q);
  }
  function crmButton(r) {
    if (r.contact_id) {
      var a = el("a", "act " + "crm", "CRM"); a.href = "/contacts/" + r.contact_id;
      a.title = "Open this contact in the CRM";
      return a;
    }
    /* A contact appears only after a real two-way exchange (invariant 23); it is never made from one message. */
    return btn("act " + "crm", "+ CRM", "Add this sender to the CRM", function () {
      toast("ok", "Not a contact yet", "People are added to the CRM after you have written to each other. Nothing is added from one message.");
    });
  }
  function fixMenu(r, host) {
    var old = host.querySelector(".fix");
    if (old) { old.parentNode.removeChild(old); return; }
    var f = el("div", "fix on");
    f.appendChild(el("div", "fl", "Move this sender to another bucket."));
    var fb = el("div", "fb");
    D.buckets.slice(1).forEach(function (b) {
      var x = btn("", "", "", function () { moveTo(r, b); });
      var d = el("span", "dot"); d.style.setProperty("background", b.color);
      x.appendChild(d); x.appendChild(el("span", "nm", b.short || b.name));
      fb.appendChild(x);
    });
    var nb = btn("", "", "New category, then move this sender there", function () {
      newCategory(function (id) { moveTo(r, { id: "c" + id }); });
    });
    nb.appendChild(el("span", "nm", "+ New"));
    fb.appendChild(nb);
    f.appendChild(fb);
    host.insertBefore(f, host.firstChild);
  }
  function moveTo(r, b) {
    post("/m/api/messages/" + r.id + "/pile", { pile: b.id }).then(function (x) {
      toast("ok", "Moved to " + x.name, "Mail from this sender goes there from now on.",
        [["Undo", function () { post(x.undo).then(load).catch(failed); }]]);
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
  var REPLY_LANG = {};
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
    var s = SCAF.filter(function (x) { return x[0] === id; })[0];
    if (!s) return "";
    var nm = firstName(r);
    var greet = lang === "nl" ? (nm ? "Hallo " + nm + "," : "Hallo,") : (nm ? "Hi " + nm + "," : "Hi,");
    return greet + "\n\n" + (lang === "nl" ? s[3] : s[2]) + "\n\n" + (lang === "nl" ? "Groet," : "Thanks,");
  }
  function grow(box) { box.style.setProperty("height", "auto"); box.style.setProperty("height", Math.min(box.scrollHeight + 2, 420) + "px"); }
  /* The reply box is a plain form: Review posts to the existing review page (then confirm=yes and the undo window).
     Draft a reply only puts text in the box (invariant 12: on a press, off until switched on, never sent). */
  function replyBox(r, host, info, text) {
    host.textContent = "";
    if (!info) return;
    var f = el("form", "reply");
    f.method = "post"; f.action = "/messages/" + r.id + "/reply/review";
    f.addEventListener("click", function (e) { e.stopPropagation(); });
    var tok = el("input"); tok.type = "hidden"; tok.name = "csrf_token"; tok.value = csrf; f.appendChild(tok);
    f.appendChild(el("div", "rlbl", "Your reply"));
    var ta = el("textarea", "rtext");
    ta.name = "body"; ta.rows = 4; ta.setAttribute("spellcheck", "true");
    ta.placeholder = "Write a reply, or pick an opening above.";
    ta.addEventListener("input", function () { grow(ta); });
    var lang = function () { return REPLY_LANG[r.id] || detectLang(r, text); };
    var note = el("div", "rnote");
    var sc = el("div", "rscaf");
    SCAF.forEach(function (x) {
      sc.appendChild(btn("act", x[1], "The standard opening, in the language set on the right.", function () {
        /* Replace only an untouched box: something you typed is never overwritten. */
        if (ta.value.trim() && ta.value.trim() !== ta.getAttribute("data-scaf")) return;
        var t = scaffoldText(r, x[0], lang());
        ta.value = t; ta.setAttribute("data-scaf", t.trim()); ta.setAttribute("data-scafid", x[0]); grow(ta); ta.focus();
      }));
    });
    var drafter = !(info && info.ai) ? null : btn("act drafter", "Draft a reply", "Read this message and write a reply to edit. Sends this one message, with private details taken out, to the AI chosen in Settings. Nothing is sent as an email until you review it.",
      function () {
        drafter.disabled = true; drafter.textContent = "Drafting…";
        note.className = "rnote on"; note.textContent = "Reading the message and writing a reply. A few seconds.";
        post("/m/api/messages/" + r.id + "/ai-draft").then(function (d) {
          if (d.error) { note.className = "rnote bad"; note.textContent = d.error; toast("bad", "No draft", d.error); return; }
          var typed = ta.value.trim() && ta.value.trim() !== ta.getAttribute("data-scaf") ? ta.value.trim() + "\n\n" : "";
          ta.value = typed + d.body; ta.setAttribute("data-scaf", typed ? "" : d.body.trim()); ta.removeAttribute("data-scafid");
          grow(ta); ta.focus();
          note.className = "rnote on"; note.textContent = d.note + (d.limit ? " " + d.used + " of " + d.limit + " drafts used this month." : "");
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
    side.appendChild(flip);
    sc.appendChild(side);
    f.appendChild(sc);
    if (info.cc && info.cc.length) {
      var cc = el("div", "rcc");
      cc.appendChild(el("span", "rcclbl", "Cc"));
      info.cc.forEach(function (a) {
        var l = el("label", "rccp keep");
        var cb = el("input"); cb.type = "checkbox"; cb.name = "cc"; cb.value = a; cb.checked = true;
        cb.addEventListener("change", function () { l.classList.toggle("keep", cb.checked); });
        l.appendChild(cb); l.appendChild(el("span", "", a));
        cc.appendChild(l);
      });
      f.appendChild(cc);
    }
    f.appendChild(note);
    f.appendChild(ta);
    var ra = el("div", "ractions");
    var send = el("button", "act send", "Review"); send.type = "submit";
    send.title = "Read it through once more. Nothing is sent until you confirm.";
    if (!info.can_send) { send.disabled = true; send.title = "This mailbox has no outgoing (SMTP) server set up."; }
    ra.appendChild(send);
    var rto = el("span", "rto"); rto.appendChild(document.createTextNode("from " + info.from));
    rto.appendChild(el("br")); rto.appendChild(document.createTextNode("to " + (info.to || []).join(", ")));
    ra.appendChild(rto);
    f.appendChild(ra);
    host.appendChild(f);
  }
  function card(r) {
    var m = el("div", "msg" + (r.waiting || r.back ? " hot" : ""));
    m.id = "m" + r.id;
    var row = el("div", "row");
    row.appendChild(el("div", "av", r.initials));
    var mid = el("div", "mid");
    var top = el("div", "top");
    top.appendChild(el("span", "who", r.from));
    if (r.unread) top.appendChild(tag("unread", "unread"));
    top.appendChild(tag("acct", r.mailbox));
    if (r.back) top.appendChild(tag("back", "back"));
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
    if (r.needs) acts.appendChild(btn("act later", "Remind me", "Take this out of the digest until a morning you pick. It comes back in the same place.",
      function () { laterMenu(r, mid); }));
    if (!D.demo) acts.appendChild(btn("act track", "+ Opp", "Make an opp of this — a piece of work that might happen — on the Pipeline board", function () { track(r); }));
    acts.appendChild(btn("act rebucket", "Wrong bucket?", "Move this to another bucket, and teach the classifier",
      function () { fixMenu(r, mb); }));
    if (r.needs) acts.appendChild(btn("act tick", "Handled", "Done: it leaves your digest. Your mailbox is not changed.",
      function () { markDone([r.id], r.id); }));
    row.appendChild(acts);
    m.appendChild(row);

    var body = el("div", "body");
    var mb = el("div", "mbody");
    var pre = el("pre", "txt", "");
    mb.appendChild(pre);
    body.appendChild(mb);
    var rep = el("div", "");
    body.appendChild(rep);
    m.appendChild(body);

    row.addEventListener("click", function () { toggle(m, r, pre, rep); });
    return m;
  }
  function toggle(m, r, pre, rep) {
    var open = m.classList.toggle("expanded");
    if (open && !pre.getAttribute("data-loaded")) {
      pre.textContent = "Loading…";
      fetch("/m/api/messages/" + r.id, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (x) { if (!x.ok) throw new Error("http"); return x.json(); })
        .then(function (d) {
          pre.textContent = d.error || d.text || "No plain-text body.";
          pre.setAttribute("data-loaded", "1");
          if (!D.demo) replyBox(r, rep, d.reply, d.text);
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

  function buckets() {
    var list = document.getElementById("list");
    list.textContent = "";
    var any = false;
    D.buckets.forEach(function (b) {
      if (off[b.id]) return;
      var items = live(b.items);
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
      groups(items).forEach(function (g) { s.appendChild(thread(g)); });
      list.appendChild(s);
    });
    if (!any && D.first_sync && D.first_sync.length) {
      var rd = el("p", "empty", "Reading your mail: starting now. Mailroom reads your newest mail first, usually within a minute. This page refreshes by itself.");
      rd.setAttribute("role", "status");
      list.appendChild(rd);
    } else if (!any) list.appendChild(el("p", "empty", !D.mailboxes ? "" : query ? "No message here matches your search." : "Everything is handled. Nothing is waiting on you."));
  }

  function openIds() {
    var s = {};
    [].forEach.call(document.querySelectorAll(".thread.unfolded"), function (t) {
      var m = t.querySelector(".msg"); if (m) s[m.id] = 1;
    });
    return s;
  }
  function render() {
    var was = openIds();
    header(); pills(); buckets();
    [].forEach.call(document.querySelectorAll(".thread"), function (t) {
      var m = t.querySelector(".msg");
      if (m && was[m.id]) t.classList.add("unfolded");
    });
  }
  var mq = document.getElementById("mq");
  if (mq) mq.addEventListener("input", function () { query = mq.value.trim().toLowerCase(); render(); });
  var fb = document.getElementById("fetchBtn");
  if (fb) fb.addEventListener("click", function () {
    fb.disabled = true; fb.textContent = "Checking\u2026";
    post("/m/api/fetch").then(function (r) {
      toast("ok", "Checking your mail", r.mailboxes + (r.mailboxes === 1 ? " mailbox is" : " mailboxes are") + " being checked now. Reload in a minute.");
    }).catch(failed).then(function () { fb.disabled = false; fb.textContent = "Fetch new mail"; });
  });
  load();
})();
