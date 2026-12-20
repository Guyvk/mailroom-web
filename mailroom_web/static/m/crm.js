/* CRM view (carbon copy of the Mac page, slice 39): the .clist table, the bulk bar and the contact panel.
   Markup, class names, words and behaviour follow the Mac page (renderCrm, colHead, drawContact, viewFields,
   editFields, oppLine). Differences: data comes from /m/api/contacts (tenant-scoped JSON), every change writes
   through to the server with an Undo toast, and clicks are delegated (data-act) because the CSP allows no
   inline handlers. Every dynamic value goes through esc() before it is put into markup. */
(function () {
  "use strict";
  var csrf = document.body.getAttribute("data-csrf") || "";
  var D = null;                                  // {contacts, hidden, tags, note}
  var byId = {};
  var SELECTED = {};                             // id -> true (transient, like the Mac)
  var SORT = { key: "shuffle", dir: 1 };
  var SHUFFLE = {};
  var visible = [];
  var CUR = null, detail = null, mode = "view", draft = {};
  var modalActions = [];
  var LAST = "￿";

  function esc(t) {
    return String(t == null ? "" : t).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function post(url, data) {
    var body = new URLSearchParams(data || {});
    body.set("csrf_token", csrf);
    return fetch(url, { method: "POST", credentials: "same-origin", body: body,
      headers: { Accept: "application/json" } }).then(function (r) {
      if (!r.ok) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          var err = new Error("http " + r.status);
          err.status = r.status;
          err.detail = r.status < 500 && typeof j.detail === "string" ? j.detail : "";   // the server's fixed words, never mail text
          throw err;
        });
      }
      if (window.mrRemindersRefresh) setTimeout(window.mrRemindersRefresh, 0);   // the Mac redraws its reminder cards after every change
      return (r.headers.get("content-type") || "").indexOf("json") > -1 ? r.json() : {};
    });
  }
  function getJson(url) {
    return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http " + r.status); return r.json(); });
  }

  /* ---- toasts (left column, like the Mac) ---- */
  function toast(kind, title, text, actions, ms) {
    var host = $("toasts");
    var t = el("div", "toast " + kind);
    var tt = el("div", "tt", title);
    var x = el("button", "tclose", "×");
    x.type = "button"; x.title = "Dismiss"; x.setAttribute("aria-label", "Dismiss");
    x.addEventListener("click", drop);
    tt.appendChild(x);
    t.appendChild(tt);
    if (text) t.appendChild(el("div", "tx", text));
    if (actions && actions.length) {
      var a = el("div", "tact");
      actions.forEach(function (ac) {
        var b = el("button", "tbtn", ac[0]);
        b.type = "button";
        b.addEventListener("click", function () { ac[1](); drop(); });
        a.appendChild(b);
      });
      t.appendChild(a);
    }
    function drop() {
      t.classList.add("out");
      setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200);
    }
    host.appendChild(t);
    if (t.scrollIntoView) t.scrollIntoView({ block: "nearest" });          // the newest toast is always in view, like the Mac
    setTimeout(drop, ms || 30000);
  }
  function failed(e) {
    toast("bad", "That did not work", e && e.detail ? e.detail + ". Nothing was changed." : "Nothing was changed. Try again.");
  }

  /* ---- modal (the Mac's askModal) ---- */
  function askModal(title, body, actions, choices) {
    modalActions = actions;
    $("mTitle").textContent = title;
    $("mBody").innerHTML = body + (choices ? '<div class="choices">' + choices.map(function (c, i) {
      return '<label class="choice"><input type="radio" name="mchoice" value="' + esc(c.value) + '"' +
        (i === 0 ? " checked" : "") + "><span>" + c.label + "</span></label>";
    }).join("") + "</div>" : "");
    $("mFoot").innerHTML = actions.map(function (a, i) {
      return '<button type="button" class="btn ' + (a.cls || "") + '" data-modal="' + i + '">' + esc(a.label) + "</button>";
    }).join("");
    $("mscrim").classList.add("on");
    $("modal").classList.add("on");
    var safe = actions.findIndex(function (a) { return a.safe; });
    var b = $("mFoot").children[safe > -1 ? safe : actions.length - 1];
    if (b) b.focus();
  }
  function closeModal() { $("mscrim").classList.remove("on"); $("modal").classList.remove("on"); modalActions = []; }
  function modalPick(i) {
    var action = modalActions[i];
    var chosen = document.querySelector("input[name=mchoice]:checked");
    var typed = $("mTyped");
    var value = chosen ? chosen.value : (typed ? typed.value : null);
    closeModal();
    if (action && action.fn) action.fn(value);
  }

  /* ---- plain helpers ---- */
  function contactLabel(c) { return c.name || c.company || c.email || "(unnamed contact)"; }
  function todayIso() {
    if (window.MrDates) return MrDates.todayIso();
    var d = new Date();
    return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
  }
  /* A follow-up is free text; when it starts with a date (2026-11-21 call about ...) it can be due. */
  function dueDate(text) { var m = /^(\d{4}-\d{2}-\d{2})/.exec(text || ""); return m ? m[1] : ""; }
  function isDue(text) { var d = dueDate(text); return !!d && d <= todayIso(); }
  function daysUntil(date) {
    var p = date.split("-").map(Number);
    var q = todayIso().split("-").map(Number);
    return Math.round((Date.UTC(p[0], p[1] - 1, p[2]) - Date.UTC(q[0], q[1] - 1, q[2])) / 86400000);
  }
  function whenText(text) {
    var d = dueDate(text);
    if (!d) return "";
    var n = daysUntil(d);
    if (n === 0) return "today";
    if (n === 1) return "tomorrow";
    if (n === -1) return "1 day overdue";
    return n < 0 ? (-n) + " days overdue" : "in " + n + " days";
  }
  function reminderHint(text) {
    if (!text) return "Empty. Set a date and a reminder appears on the day.";
    var w = whenText(text);
    return w ? "Due " + w + ". It shows in the Reminders column of the Pipeline and stays there until you clear it or set a new date."
      : "No date at the start, so it never shows as due.";
  }
  function noteOf(text) { var d = dueDate(text); return (d ? String(text).slice(d.length) : String(text || "")).trim(); }
  function fmtDay(v) { return window.MrDates ? MrDates.fmt(v, false) : String(v).slice(0, 10); }
  function linkifyNotes(text) {
    return esc(text).replace(/\b(?:https?:\/\/|www\.)[^\s<>"'()]+[^\s<>"'().,;:!?]/gi, function (u) {
      return '<a href="' + (/^www\./i.test(u) ? "https://" + u : u) + '" target="_blank" rel="noopener">' + u + "</a>";
    }).replace(/\n/g, "<br>");
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  /* ---- data ---- */
  function index() {
    byId = {};
    D.contacts.concat(D.hidden).forEach(function (c) { byId[c.id] = c; });
  }
  var first = true, WANT_TAG = "";
  function load() {
    var qs = first ? window.location.search : "";
    return getJson("/m/api/contacts" + qs).then(function (d) {
      D = d; index();
      if (first) {
        var p = new URLSearchParams(window.location.search);
        if (p.get("sort") === "name") SORT = { key: "name", dir: 1 };
        if (p.get("q")) $("q").value = p.get("q").slice(0, 100);
        var wantKind = p.get("kind");
        if (wantKind === "person" || wantKind === "organisation" || wantKind === "unknown") $("filter").value = wantKind;
        WANT_TAG = (p.get("tag") || "").slice(0, 40);
        if (d.note) toast("ok", "Done", d.note.text, [["Undo", function () { undoNote(d.note.action); }]]);
        var open = parseInt(p.get("open"), 10);
        if (window.history && history.replaceState && window.location.search) history.replaceState(null, "", "/m/crm");
        first = false;
        renderCrm();
        announcePeople();
        checkDuplicates();
        if (open) openContact(open);
        /* "+ CRM" on a Digest row: a new contact with the sender's name and address filled in. Nothing is saved until Save. */
        var newEmail = (p.get("newemail") || "").slice(0, 254), newName = (p.get("newname") || "").slice(0, 200);
        if (!open && (newEmail || newName)) {
          newContact();
          if (detail && detail.id === null) {
            detail.name = newName; draft = {};
            if (newName) draft.name = newName;
            if (newEmail) { draft.emails = newEmail; ADDR = [{ a: newEmail, t: "" }]; ADDR_KEY = String(detail.id); }
            drawContact();
          }
        }
        return;
      }
      renderCrm();
      announcePeople();          // people who arrived while the page was open get their toast too (the Mac's pullIntake)
      checkDuplicates();
    }).catch(function () { $("crmLede").textContent = "Could not load. Reload the page."; });
  }
  /* ---- New people (slice 58): entries from Let's stay in contact. Nothing is added without a press. ---- */
  var announcedIds = {}, DUP_LATER = {};
  function plainDate(iso) { return iso ? iso : "no day chosen"; }
  function renderPeople() {
    var box = $("people"), list = (D && D.people) || [];
    var tn = document.querySelector("#tabs .tn");
    if (!tn && list.length) {                        // the server draws the badge only when the page opened with someone waiting
      var tab = document.querySelector('#tabs a[href="/m/crm"], #tabs a[href="/contacts"]');
      if (tab) { tab.appendChild(document.createTextNode(" ")); tn = document.createElement("b"); tn.className = "tn"; tn.title = "New people waiting for you"; tab.appendChild(tn); }
    }
    if (tn) { tn.textContent = list.length + " new"; tn.hidden = !list.length; }
    if (!box) return;
    box.hidden = !list.length;
    if (!list.length) { box.innerHTML = ""; return; }
    var h = '<h2>' + esc(plural(list.length, "new person", "new people")) + '</h2>' +
      '<p class="sub">They typed their own details through your private link. Nothing is added until you press Add.</p>';
    list.forEach(function (p) {
      var meta = [p.company, p.role, p.location, p.email, p.phone].filter(Boolean).map(esc).join(" · ");
      h += '<div class="npcard" data-person="' + p.id + '"><span class="npname">' + esc(p.name) + '</span>' +
        (meta ? '<span class="npmeta">' + meta + '</span>' : "") +
        '<span class="npmeta">Catch up: ' + esc(plainDate(p.catch_up_on)) + '</span>' +
        (p.project_title ? '<span class="npmeta">Project: ' + esc(p.project_title) + '</span>' : "") +
        (p.note ? '<span class="npnote">' + esc(p.note) + '</span>' : "");
      if (p.dup) {
        h += '<div class="npdup"><b>Might already be in your CRM:</b> <a href="#" data-open="' + p.dup.id + '">' +
          esc(p.dup.name || p.dup.company || p.dup.email || "this contact") + '</a>' +
          (p.dup.why ? " (" + esc(p.dup.why) + ")" : "") +
          (p.dup.email ? " · " + esc(p.dup.email) : "") + '</div>' +
          '<p class="sub npwhy">Worked out when the form entry came in. Nothing is merged unless you say so.</p>';
      }
      h += '<div class="npact"><button type="button" class="btn primary" data-pact="add" data-pid="' + p.id + '">Add</button>' +
        (p.dup ? '<button type="button" class="btn" data-pact="merge" data-pid="' + p.id + '">Merge into them</button>' +
          '<button type="button" class="btn" data-pact="not-same" data-pid="' + p.id + '">Not the same person</button>' : "") +
        '<button type="button" class="btn" data-pact="dismiss" data-pid="' + p.id + '">Dismiss</button>' +
        '</div></div>';
    });
    box.innerHTML = h;
  }
  var WELCOME_LINE = { sent: " Welcome mail sent.", queued: " Welcome mail queued.", failed: " The welcome mail did not go.",
    uncertain: " The welcome mail may not have gone.", skipped: " No welcome mail: already welcomed or over the daily limit.",
    cancelled: " The welcome mail was cancelled." };
  function announcePeople() {
    /* The Mac: one toast per person, "NAME added themselves"; a possible duplicate or a failed welcome is a warning. */
    var list = ((D && D.people) || []).filter(function (p) { return !announcedIds[p.id]; });
    list.forEach(function (p) { announcedIds[p.id] = true; });
    /* A possible duplicate is asked about in the one box (checkDuplicates), not announced again by a toast over it. */
    list = list.filter(function (p) { return !(p.dup && !DUP_LATER[p.id]); });
    if (!list.length) return;
    if (list.length > 3) {
      toast("ok", plural(list.length, "new person", "new people"), "They sent their details through Let's stay in contact.",
        [["Open", function () { var b = $("people"); if (b && b.scrollIntoView) b.scrollIntoView({ block: "start" }); }]], 12000);
      return;
    }
    list.forEach(function (p) {
      var who = p.name || p.email || "Someone", warn = !!p.dup || p.welcome === "failed" || p.welcome === "uncertain";
      var text = p.dup ? "Possibly " + (p.dup.name || p.dup.email || "someone already in your CRM") + " already" +
          (p.dup.why ? " (" + p.dup.why + ")" : "") + " \u2014 have a look before you add them."
        : "Filled in the form on your phone. Waiting in New people, like anyone you have not added yet.";
      text += WELCOME_LINE[p.welcome] || "";
      toast(warn ? "warn" : "ok", who + " added themselves", text,
        [["Open", function () {
          var b = document.querySelector('[data-person="' + p.id + '"]') || $("people");
          if (b && b.scrollIntoView) b.scrollIntoView({ block: "start" });
        }]], 30000);
    });
  }
  /* "Already in your CRM?" (the Mac's checkDuplicates): a possible duplicate from the phone is a decision, asked in the
     middle of the screen when the page opens, one at a time, both people side by side. Later puts that one off until
     the page opens again. */
  function checkDuplicates() {
    if ($("modal").classList.contains("on")) return;
    var all = ((D && D.people) || []).filter(function (x) { return x.dup && !DUP_LATER[x.id]; });
    if (!all.length) return;
    all.forEach(function (x) { DUP_LATER[x.id] = true; });         /* asked once per page: never a chain of boxes */
    var line = function (x) { return [x.email, x.phone, x.company].filter(Boolean).map(esc).join(" \u00b7 ") || "no details"; };
    var openBoth = function (p) {
      var b = document.querySelector('[data-person="' + p.id + '"]'); if (b && b.scrollIntoView) b.scrollIntoView({ block: "start" });
      guardedOpen(p.dup.id);
    };
    if (all.length > 1) {
      /* Two or more: ONE box for all of them, each with its own three buttons (nothing is merged without a press). */
      DUP_BOX = {};
      var body = "<p>" + all.length + " people who filled in the form might already be in your CRM.</p>" + all.map(function (p) {
        var d = p.dup;
        DUP_BOX[p.id] = p;
        return '<div class="dupitem"><p><b>' + esc(p.name || p.email || "Someone") + '</b><br><span class="dupline">' + line(p) + "</span></p>" +
          "<p>looks like <b>" + esc(d.name || d.company || d.email || "someone") + "</b> \u2014 " + esc(d.why || "same person") +
          '<br><span class="dupline">' + line(d) + "</span></p>" +
          '<div class="dupacts"><button type="button" class="btn primary" data-dup="merge" data-pid="' + p.id + '">Merge into them</button>' +
          '<button type="button" class="btn" data-dup="not-same" data-pid="' + p.id + '">Not the same person</button>' +
          '<button type="button" class="btn" data-dup="open" data-pid="' + p.id + '">Open both</button></div></div>';
      }).join("") + '<p class="hint">Merging keeps the person already in your CRM and folds the new entry into them. You can undo it for 30 seconds. Anything you leave stays under New people.</p>';
      askModal("Already in your CRM?", body, [{ label: "Later", safe: true }]);
      return;
    }
    var p = all[0], d = p.dup;
    askModal("Already in your CRM?",
      "<p><b>" + esc(p.name || p.email || "Someone") + "</b> filled in the form on your phone" + (p.when ? " on " + esc(fmtDay(p.when.slice(0, 10))) : "") +
      '.<br><span class="dupline">' + line(p) + "</span></p>" +
      "<p>They look like <b>" + esc(d.name || d.company || d.email || "someone") + "</b>, who is in the CRM already \u2014 <b>" + esc(d.why || "same person") +
      '</b>.<br><span class="dupline">' + line(d) + "</span></p>" +
      '<p class="hint">Merging keeps ' + esc(d.name || d.company || d.email || "them") + " and folds the new entry into them. You can undo it for 30 seconds.</p>",
      [{ label: "Merge into them", cls: "primary", fn: function () { personAct("merge", p.id); } },
       { label: "Not the same person", fn: function () { personAct("not-same", p.id); } },
       { label: "Open both", fn: function () { openBoth(p); } },
       { label: "Later", safe: true }]);
  }
  var DUP_BOX = {};
  /* The buttons inside the one box for several possible duplicates. */
  document.addEventListener("click", function (e) {
    var t = e.target.closest && e.target.closest("[data-dup]");
    if (!t) return;
    var p = DUP_BOX[t.getAttribute("data-pid")];
    if (!p) return;
    closeModal();
    if (t.getAttribute("data-dup") === "open") {
      var b = document.querySelector('[data-person="' + p.id + '"]'); if (b && b.scrollIntoView) b.scrollIntoView({ block: "start" });
      guardedOpen(p.dup.id);
    } else personAct(t.getAttribute("data-dup"), p.id);
  });
  function personAct(act, id) {
    post("/m/api/people/" + id + "/" + act).then(function (r) {
      var words = { add: ["Added", "They are in your contacts, with a reminder on the day you chose."],
        merge: ["Merged", "Their details are on the contact you already had. You can undo this for 30 seconds."],
        "not-same": ["Kept apart", "They stay in New people as a separate person."],
        dismiss: ["Cleared", "They are gone from New people. You can undo this for 30 seconds."] }[act];
      return load().then(function () {
        if (act === "add" && r && r.id) openContact(r.id);
        toast("ok", words[0], words[1], [["Undo", function () {
          post(r.undo).then(load).catch(failed);
        }]], act === "merge" || act === "dismiss" ? 30000 : 10000);
      });
    }).catch(function (e) { failed(e); load(); });
  }
  function undoNote(action) {
    post(action).then(function () { load(); if (CUR) openContact(CUR, true); }).catch(failed);
  }

  /* ---- list ---- */
  function reshuffle(rerender) {
    SHUFFLE = {};
    D.contacts.concat(D.hidden).forEach(function (c) { SHUFFLE[c.id] = Math.random(); });
    if (rerender) { SORT = { key: "shuffle", dir: 1 }; renderCrm(); }
  }
  function shuffleRank(c) { if (SHUFFLE[c.id] === undefined) SHUFFLE[c.id] = Math.random(); return SHUFFLE[c.id]; }
  var SORT_KEYS = {
    shuffle: shuffleRank,
    name: function (c) { return contactLabel(c) === "(unnamed contact)" ? LAST : contactLabel(c).toLowerCase(); },
    co: function (c) { return (c.company || LAST).toLowerCase(); },
    ad: function (c) { return (c.email || LAST).toLowerCase(); },
    st: function (c) { return -(c.st_rank || 0); },   /* the Mac: most marks first (it counts meetings, which are not here) */
    rem: function (c) { return c.follow_up || LAST; },
    tick: function (c) { return c.confirmed ? 0 : 1; }
  };
  /* Your own tags (colours) and contact fields (extra columns), slice 44. With neither, nothing here shows. */
  function tagColor(name) {
    var l = (D && D.tag_list || []).filter(function (t) { return t.name.toLowerCase() === String(name).toLowerCase(); })[0];
    return l ? l.color : "";
  }
  function colFields() { return ((D && D.fields) || []).filter(function (f) { return f.column; }); }
  function colValue(c, f) { return (c.cols && c.cols[f.id]) || ""; }
  function sorter() {
    var cf = /^x(\d+)$/.exec(SORT.key);
    if (cf) {
      var fid = parseInt(cf[1], 10), fo = ((D && D.fields) || []).filter(function (f) { return f.id === fid; })[0];
      if (fo) SORT_KEYS[SORT.key] = function (c) { return (colValue(c, fo) || LAST).toLowerCase(); };
    }
    var key = SORT_KEYS[SORT.key] || SORT_KEYS.name, shuffled = SORT.key === "shuffle";
    return function (a, b) {
      var x = key(a), y = key(b);
      if (x < y) return -SORT.dir;
      if (x > y) return SORT.dir;
      return shuffled ? 0 : SORT_KEYS.name(a).localeCompare(SORT_KEYS.name(b));
    };
  }
  function sortBy(key) { SORT = SORT.key === key ? { key: key, dir: -SORT.dir } : { key: key, dir: 1 }; renderCrm(); }

  /* Search ignores accents and apostrophes on both sides: muller finds Müller, Müller finds muller, oneill finds O'Neill.
     The words are matched here in the browser, over what the server already opened for this user: nothing new is stored. */
  var FOLD_MAP = { "\u00f8": "o", "\u00df": "ss", "\u00e6": "ae", "\u0153": "oe", "\u0142": "l", "\u0111": "d", "\u00f0": "d", "\u00fe": "th" };
  function fold(text) {
    var t = String(text || "").toLowerCase();
    try { t = t.normalize("NFKD"); } catch (e) { /* old browser: accents stay */ }
    return t.replace(/[\u0300-\u036f]/g, "").replace(/['\u2019\u2018\u02bc`\u00b4]/g, "").replace(/[\u00f8\u00df\u00e6\u0153\u0142\u0111\u00f0\u00fe]/g, function (ch) { return FOLD_MAP[ch]; });
  }
  function matchesQuery(c, q) {
    if (!q) return true;
    var hay = fold([c.name, c.company, c.location, c.email, c.notes, c.follow_up, c.job_title].concat(c.emails || []).concat(c.tags || [])
      .filter(Boolean).join(" "));
    return hay.indexOf(fold(q)) > -1;
  }
  var PHONE_DAYS = 30;
  function isPhoneRecent(c) {                       /* the Mac's phone filter: added themselves in the last 30 days */
    if (!c.phone_at) return false;
    var t = Date.parse(c.phone_at + "T12:00:00");
    return !isNaN(t) && Date.now() - t < PHONE_DAYS * 864e5;
  }
  function passesFilter(c, f) {
    if (f === "hidden") return c.hidden;
    if (c.hidden) return false;
    if (f === "person" || f === "organisation" || f === "unknown") return c.kind === f;
    if (f === "imported") return c.imported;
    if (f === "addressed") return !!c.email;
    if (f === "unaddressed") return !c.email;
    if (f === "confirmed") return !!c.confirmed;
    if (f === "unconfirmed") return !c.confirmed;
    if (f === "phone") return isPhoneRecent(c);
    if (f === "new" || f === "merged") return (c.status || []).some(function (s) { return s.k === (f === "new" ? "new" : "merge"); });
    if (f === "followup") return !!c.follow_up;
    if (f === "due") return isDue(c.follow_up);
    return true;
  }
  function passesTag(c, t) {
    if (!t) return true;
    if (t === "none") return !(c.tags || []).length;
    return (c.tags || []).some(function (x) { return x.toLowerCase() === t.toLowerCase(); });
  }
  function fillTags() {
    var sel = $("ftag"), keep = sel.value || WANT_TAG;
    WANT_TAG = "";
    sel.innerHTML = '<option value="">Any discipline</option><option value="none">No discipline set</option>' +
      D.tags.map(function (t) { return '<option value="' + esc(t) + '">' + esc(t) + "</option>"; }).join("");
    sel.value = keep;
    if (sel.value !== keep) sel.value = "";
  }
  function remindersShowing() { var v = $("filter").value; return v === "due" || v === "followup"; }

  function colHead() {
    var rem = remindersShowing();
    function th(key, label, cls, title) {
      var on = SORT.key === key;
      return '<button type="button" class="so' + (on ? " on" : "") + " " + (cls || "") + '" data-sort="' + key +
        '" title="' + (title || "Sort by " + label.toLowerCase()) + '">' + label + ' <span class="ar">' +
        (on ? (SORT.dir > 0 ? "&#9650;" : "&#9660;") : "") + "</span></button>";
    }
    return '<div class="chead"><span><input type="checkbox" class="selbox" id="selAll" data-pickall="1" ' +
      'title="Select everything the filter is showing"></span>' +
      th("tick", "&#10003;", "", "Sort by confirmed") + th("name", "Name") + th("co", "Company", "co") + th("ad", "Address") +
      colFields().map(function (f) { return th("x" + f.id, esc(f.label), "xc"); }).join("") +
      (rem ? th("rem", "Reminder", "rm") : "") + th("st", "Status", "st") + "</div>";
  }

  function renderCrm() {
    if (!D) return;
    renderPeople();
    var all = D.contacts, total = all.length;
    var withAddr = all.filter(function (c) { return !!c.email; }).length;
    var confirmed = all.filter(function (c) { return c.confirmed; }).length;
    $("crmLede").innerHTML = "<b>" + plural(total, "contact"/*w*/, "contacts"/*w*/) + ".</b> " + withAddr + " with an address.";
    $("crmSub").textContent = (total - confirmed) + " not confirmed yet. Click any contact to open it. " +
      "Edits are saved to your account at once and can be undone.";
    var tc = document.querySelector("#tabs .tc");
    if (tc) tc.textContent = total;

    if (!Object.keys(SHUFFLE).length) reshuffle(false);
    fillTags();
    var q = ($("q").value || "").trim().toLowerCase();
    var f = $("filter").value, tg = $("ftag").value;
    var pool = f === "hidden" ? D.hidden : all;
    var shown = pool.filter(function (c) { return matchesQuery(c, q) && passesFilter(c, f) && passesTag(c, tg); });
    $("crmCount").textContent = (f === "hidden" ? plural(shown.length, "removed contact", "removed contacts") + " shown"
      : (shown.length === total ? shown.length + " shown" : shown.length + " of " + total + " shown")) +
      " · " + confirmed + " confirmed";
    if (f === "phone") shown.sort(function (a, b) { return String(b.phone_at).localeCompare(String(a.phone_at)); });   /* newest first is the point of it */
    else shown.sort(sorter());
    visible = shown.map(function (c) { return c.id; });

    var rem = remindersShowing();
    var list = $("clist"), xf = colFields();
    list.classList.toggle("withrem", rem);
    list.classList.toggle("xcols", xf.length > 0);
    list.style.setProperty("--xc", String(xf.length));
    list.innerHTML = (shown.length ? colHead() : "") + (shown.length ? shown.map(function (c) {
      var due = isDue(c.follow_up);
      return '<div class="crow' + (CUR === c.id ? " sel" : "") + (c.hidden ? " gone" : "") + '" data-row="' + c.id + '" tabindex="0">' +
        '<label class="pickcell" aria-label="Select ' + esc(contactLabel(c)) + '"><input type="checkbox" class="selbox" data-pick="' +
        c.id + '"' + (SELECTED[c.id] ? " checked" : "") + "></label>" +
        '<span class="tick' + (c.confirmed ? "" : " off") + '" title="' + (c.confirmed ? "Confirmed" : "Not confirmed") + '">&#10003;</span>' +
        '<span class="nm">' + esc(contactLabel(c)) + "</span>" +
        '<span class="co">' + esc(c.company || "") + "</span>" +
        '<span class="ad' + (c.email ? "" : " none") + '">' + esc(c.email || "no address") + "</span>" +
        xf.map(function (f) { return '<span class="xc">' + esc(colValue(c, f)) + "</span>"; }).join("") +
        (rem ? '<span class="rm' + (due ? " due" : "") + '">' + (c.follow_up ? esc(c.follow_up) +
          (whenText(c.follow_up) ? " <i>" + esc(whenText(c.follow_up)) + "</i>" : "") : "—") + "</span>" : "") +
        '<span class="st">' + (c.hidden ? '<span class="gone-tag">not a contact</span>' : "") +
        (f === "phone" && c.phone_at ? '<span class="phone-tag" title="Added themselves on the phone form">' + esc(fmtDay(c.phone_at)) + "</span>" : "") +
        (c.status || []).map(function (s) {
          return '<span class="' + ({ "new": "new-tag", dup: "dup-tag", merge: "merge-tag", edited: "edited" }[s.k] || "edited") + '"' +
            (s.k === "dup" ? ' title="Might already be in your contacts"' : "") + ">" + esc(s.t) + "</span>";
        }).join("") + "</span></div>";
    }).join("") : '<div class="empty emptybox"></div>');
    if (!shown.length) {
      var e = list.firstChild;
      e.textContent = total || D.hidden.length ? "Nothing matches." : "No contacts yet. Someone appears here after you have written to each other, or you can bring your contacts in with Import.";
    }
    var box = $("selAll");
    if (box) box.checked = visible.length > 0 && visible.every(function (v) { return SELECTED[v]; });
    renderBulk();
  }

  /* ---- selection and the bulk bar ---- */
  function picked() { return Object.keys(SELECTED).map(function (k) { return byId[k]; }).filter(Boolean); }
  function pick(id, on) {
    if (on) SELECTED[id] = true; else delete SELECTED[id];
    renderBulk();
    var box = $("selAll");
    if (box) box.checked = visible.length > 0 && visible.every(function (v) { return SELECTED[v]; });
  }
  function pickAll(on) { visible.forEach(function (id) { if (on) SELECTED[id] = true; else delete SELECTED[id]; }); renderCrm(); }
  function clearPick() { SELECTED = {}; renderCrm(); }
  function renderBulk() {
    var bar = $("bulk"), ps = picked(), n = ps.length;
    bar.classList.toggle("on", n > 0);
    document.body.classList.toggle("picking", n > 0);
    if (!n) { bar.innerHTML = ""; return; }
    var live = ps.filter(function (c) { return !c.hidden; }).length;
    var gone = n - live;
    var toConfirm = ps.filter(function (c) { return !c.hidden && !c.confirmed; }).length;
    var toUnconfirm = ps.filter(function (c) { return !c.hidden && c.confirmed; }).length;
    bar.innerHTML = '<span class="n">' + n + " selected</span>" +
      '<button type="button" class="btn primary" data-act="bulk-confirm"' + (toConfirm ? "" : " disabled") + ">Confirm " + (toConfirm || "") + "</button>" +
      '<button type="button" class="btn" data-act="bulk-unconfirm"' + (toUnconfirm ? "" : " disabled") + ">Unconfirm " + (toUnconfirm || "") + "</button>" +
      (live ? '<button type="button" class="btn" data-act="bulk-tag">Tag ' + live + "</button>" : "") +
      (live > 1 ? '<button type="button" class="btn" data-act="bulk-merge">Merge ' + live + "</button>" : "") +
      (gone ? '<button type="button" class="btn" data-act="bulk-restore">Restore ' + gone + "</button>" : "") +
      (live ? '<button type="button" class="btn danger" data-act="bulk-hide">Not a contact ' + live + "</button>" : "") +
      '<span class="sp"></span><button type="button" class="btn" data-act="bulk-clear">Clear</button>';
  }

  /* Several writes in a row; the toast's Undo walks them back newest first. */
  function chain(urls, extra) {
    return urls.reduce(function (p, u) { return p.then(function () { return post(u[0], u[1]); }); }, Promise.resolve());
  }
  function undoAll(urls) {
    return chain(urls.slice().reverse().map(function (u) { return [u]; })).then(refresh).catch(function () { failed(); refresh(); });
  }
  function refresh() { return load().then(function () { if (CUR) return openContact(CUR, true); }); }

  function bulkHide() {
    var ids = picked().filter(function (c) { return !c.hidden; }).map(function (c) { return c.id; });
    if (!ids.length) return;
    var named = ids.slice(0, 3).map(function (id) { return esc(contactLabel(byId[id])); }).join(", ");
    var more = ids.length > 3 ? ", and " + (ids.length - 3) + " more" : "";
    askModal("Remove " + plural(ids.length, "contact"/*w*/, "contacts"/*w*/) + "?",
      "<b>" + named + esc(more) + "</b>.<br><br>They disappear from the CRM and Mailroom will not add their addresses again. " +
      "Nothing is deleted from your mail. You can undo this from the toast, or bring them back from the " +
      "<b>Not a contact</b> filter.",
      [{ label: "Remove " + ids.length, cls: "danger", fn: function () { doHide(ids); } }, { label: "Cancel", safe: true }]);
  }
  /* Bulk writes: if request k of n fails, the k-1 done keep their Undo and the toast says so. */
  function partial(undo, total, what) {
    toast("bad", "Some were changed", plural(undo.length, "contact was", "contacts were") + " " + what + " of " + total +
      "; the rest were not. Undo puts back the ones that changed.", [["Undo", function () { undoAll(undo); }]], 12000);
  }
  function doHide(ids) {
    var undo = [], bad = false;
    ids.reduce(function (p, id) {
      return p.then(function () { return post("/m/api/contacts/" + id + "/hide").then(function (r) { undo.push(r.undo); }); });
    }, Promise.resolve()).catch(function () { bad = true; }).then(function () {
      if (undo.length) SELECTED = {};
      if (CUR && ids.slice(0, undo.length).indexOf(CUR) > -1) closeContact(true);
      if (bad && !undo.length) failed();
      else if (bad) partial(undo, ids.length, "removed");
      else toast("ok", "Removed", plural(ids.length, "contact is", "contacts are") + " gone from your contacts. Mailroom will not add " +
        (ids.length === 1 ? "it" : "them") + " again.", [["Undo", function () { undoAll(undo); }]]);
    }).then(load);
  }
  /* Confirm / Unconfirm: one write per contact that would change; if one fails the ones done keep their Undo. */
  function bulkConfirm(value) {
    var todo = picked().filter(function (c) { return !c.hidden && !!c.confirmed !== value; });
    if (!todo.length) return;
    var undo = [], bad = false;
    todo.reduce(function (p, c) {
      return p.then(function () {
        return post("/m/api/contacts/" + c.id + "/edit", { confirmed: value ? "1" : "0" }).then(function (r) { undo.push(r.undo); });
      });
    }, Promise.resolve()).catch(function () { bad = true; }).then(function () {
      if (undo.length && !bad) SELECTED = {};
      if (bad && !undo.length) failed();
      else if (bad) partial(undo, todo.length, value ? "confirmed" : "unconfirmed");
      else toast("ok", value ? "Confirmed" : "Unconfirmed", plural(todo.length, "contact is", "contacts are") + (value ? " now confirmed." : " no longer confirmed."),
        [["Undo", function () { undoAll(undo); }]]);
    }).then(refresh);
  }
  function bulkRestore() {
    var ids = picked().filter(function (c) { return c.hidden; }).map(function (c) { return c.id; });
    var undos = [];
    ids.reduce(function (p, id) { return p.then(function () { return post("/m/api/contacts/" + id + "/show").then(function (r) { if (r && r.undo) undos.push(r.undo); }); }); }, Promise.resolve())
      .then(function () {
        SELECTED = {};
        toast("ok", "Restored", plural(ids.length, "contact is", "contacts are") + " back in your contacts.", [["Undo", function () {
          undos.reduce(function (p, u) { return p.then(function () { return post(u); }); }, Promise.resolve()).then(load).catch(function () { failed(); load(); });
        }]]);
      })
      .then(load).catch(function () { failed(); load(); });
  }
  function mergeScore(c) {
    return (c.email ? 1000 : 0) + (c.emails || []).length * 50 + (c.msg_in + c.msg_out) + (c.company ? 5 : 0) + (c.name ? 5 : 0) +
      String(c.notes || "").length / 1000;
  }
  function bulkMerge() {
    var ps = picked().filter(function (c) { return !c.hidden; });
    if (ps.length < 2) return;
    var ranked = ps.slice().sort(function (a, b) { return mergeScore(b) - mergeScore(a); });
    askModal("Merge " + ps.length + " contacts",
      "Everything is combined into the record you keep: addresses, phone numbers, links, tags and notes are added together " +
      "and nothing is discarded. The others stop appearing as rows. Every merge is logged, and you can undo it for 30 seconds." +
      "<br><br>Which record do you want to keep?",
      [{ label: "Merge", cls: "primary", fn: function (keep) { doMerge(parseInt(keep, 10), ps); } }, { label: "Cancel", safe: true }],
      ranked.map(function (c) {
        return { value: c.id, label: "<b>" + esc(contactLabel(c)) + '</b><span class="cmeta">' + esc(c.email || "no address") +
          (c.company ? " · " + esc(c.company) : "") + "</span>" };
      }));
  }
  function doMerge(keep, ps) {
    var others = ps.filter(function (c) { return c.id !== keep; }), undo = [], bad = false;
    others.reduce(function (p, c) {
      return p.then(function () { return post("/m/api/contacts/" + keep + "/merge", { other_id: c.id }).then(function (r) { undo.push(r.undo); }); });
    }, Promise.resolve()).catch(function () { bad = true; }).then(function () {
      var done = others.slice(0, undo.length);
      if (done.length) SELECTED = {};
      if (CUR && done.some(function (c) { return c.id === CUR; })) closeContact(true);
      if (bad && !undo.length) failed();
      else if (bad) toast("bad", "Some were merged", plural(done.length, "contact was", "contacts were") + " merged into the one you kept, out of " +
        others.length + "; the rest were not. You can undo the merged ones for 30 seconds.", [["Undo", function () { undoMerges(undo); }]], 30000);
      else toast("ok", "Merged", plural(others.length + 1, "contact"/*w*/, "contacts"/*w*/) + " are now one. You can undo this for 30 seconds.",
        [["Undo", function () { undoMerges(undo); }]], 30000);
    }).then(load);
  }
  /* Newest merge first; the first refusal (the 30 seconds ran out) stops it and the toast says what happened. */
  function undoMerges(urls) {
    var left = urls.slice().reverse(), n = 0, stopped = false;
    return left.reduce(function (p, u) {
      return p.then(function () { if (stopped) return; return post(u).then(function () { n++; }).catch(function () { stopped = true; }); });
    }, Promise.resolve()).then(function () {
      if (stopped) toast("bad", "Could not undo everything", (n ? plural(n, "merge was", "merges were") + " undone; the rest" : "Nothing was undone: it") +
        " can no longer be undone, because the 30 seconds are over.");
      return refresh();
    });
  }
  function bulkTag() {
    var ids = picked().filter(function (c) { return !c.hidden; }).map(function (c) { return c.id; });
    if (!ids.length) return;
    askModal("Tag " + plural(ids.length, "contact"/*w*/, "contacts"/*w*/),
      "This tag is added to each of them. Tags already there stay." +
      '<input id="mTyped" class="typed" autocomplete="off" spellcheck="false" maxlength="40" placeholder="Tag" aria-label="Tag" list="mTagList">' +
      '<datalist id="mTagList">' + ((D && D.tag_list) || []).map(function (t) { return '<option value="' + esc(t.name) + '">'; }).join("") + "</datalist>",
      [{ label: "Add tag", cls: "primary", fn: function (tag) { doTag(ids, tag); } }, { label: "Cancel", safe: true }]);
    var input = $("mTyped"), btn = $("mFoot").children[0];
    btn.disabled = true;
    input.addEventListener("input", function () { btn.disabled = !input.value.trim(); });
    input.addEventListener("keydown", function (e) { if (e.key === "Enter" && input.value.trim()) { e.preventDefault(); modalPick(0); } });
    input.focus();
  }
  function doTag(ids, tag) {
    tag = (tag || "").replace(/[,;\n]/g, " ").trim().slice(0, 40);
    if (!tag) return;
    var undo = [], bad = false;
    ids.reduce(function (p, id) {
      return p.then(function () {
        var tags = (byId[id].tags || []).concat([tag]).join(", ");
        return post("/m/api/contacts/" + id + "/edit", { tags: tags }).then(function (r) { undo.push(r.undo); });
      });
    }, Promise.resolve()).catch(function () { bad = true; }).then(function () {
      if (undo.length) SELECTED = {};
      if (bad && !undo.length) failed();
      else if (bad) partial(undo, ids.length, "tagged");
      else toast("ok", "Tagged", "“" + tag + "” added to " + plural(ids.length, "contact"/*w*/, "contacts"/*w*/) + ".", [["Undo", function () { undoAll(undo); }]]);
    }).then(refresh);
  }

  /* ---- the panel ---- */
  function openDrawer() { $("panel").classList.add("on"); $("scrim").classList.add("on"); }
  function closeDrawer() { $("panel").classList.remove("on"); $("scrim").classList.remove("on"); }

  function openContact(id, quiet) {
    return getJson("/m/api/contacts/" + id).then(function (d) {
      CUR = id; detail = d; draft = {};
      if (!quiet) mode = "view";
      drawContact();
      openDrawer();
      renderCrm();
    }).catch(function () { if (!quiet) failed(); });
  }
  /* A NEW contact is saved only by Save: leaving a non-empty new form asks first (Keep editing is the default). */
  function newFormDirty() { return mode === "edit" && detail && detail.id === null && Object.keys(draft).length > 0; }
  function askDiscardNew(go) {
    askModal("Discard this contact?", "It has not been saved yet. Nothing is added unless you press Save.",
      [{ label: "Discard", cls: "danger", fn: go }, { label: "Keep editing", safe: true }]);
  }
  function closeContact(force) {
    var go = function () {
      CUR = null; detail = null; draft = {}; mode = "view";
      closeDrawer();
      renderCrm();
    };
    if (!force && newFormDirty()) { askDiscardNew(go); return; }
    if (!force && mode === "edit" && Object.keys(draft).length) { saveContact().then(function (ok) { if (ok !== false) go(); }); return; }   // closing saves, like the Mac
    go();
  }

  function row(label, value, cls) { return '<div class="vrow' + (cls ? " " + cls : "") + '"><dt>' + label + "</dt><dd>" + value + "</dd></div>"; }

  function oppLine(o) {
    var closed = !!o.final;
    var when = o.archived ? "archived" : (!closed && o.due ? "next " + fmtDay(o.due) : "");
    var where = closed ? "Closed" + (o.outcome_name ? " · " + o.outcome_name : "") : o.stage_name;
    var cls = ["oppline"];
    if (o.archived) cls.push("gone"); else if (!closed && o.due && o.due <= todayIso()) cls.push("due");
    return '<a class="' + cls.join(" ") + '" href="/m/pipeline?opp=' + o.id + '" title="Open this opportunity">' +
      '<span class="olt">' + esc(o.title || "(unnamed)") + "</span>" +
      '<span class="olm">' + esc(where) + (when ? " · " + esc(when) : "") +
      (o.next_step && !o.archived && !closed ? " — " + esc(o.next_step) : "") + "</span>" +
      '<span class="olo">Open</span></a>';
  }
  function oppsBlock(c) {
    var h = '<div class="fsec row">Pipeline <a class="fixb" href="/m/pipeline?new=' + c.id + '" title="A new opportunity with them">+ New</a></div>';
    if (!c.projects.length) h += '<div class="vempty">No opportunity with them' + (c.archived_projects.length ? " on the board" : " yet") + ".</div>";
    h += c.projects.map(oppLine).join("");
    if (c.archived_projects.length) h += '<div class="fsec">Archived · ' + c.archived_projects.length + "</div>" + c.archived_projects.map(oppLine).join("");
    return h;
  }
  /* The Mac's merged_from: who was folded into this card. While the 30 seconds last the card can take the merge back. */
  function mergedBlock(c) {
    var m = c.merged_from || [];
    if (!m.length) return "";
    var h = '<div class="fsec">Merged into this card</div>';
    m.forEach(function (o) {
      h += '<div class="oppline"><span class="olt">' + esc(o.name) + '</span><span class="olm">' + (o.when ? "Merged " + esc(fmtDay(o.when)) : "Merged earlier") + "</span>" +
        (o.merge_id ? '<button type="button" class="btn" data-act="unmerge" data-mid="' + o.merge_id + '" data-mname="' + esc(o.name) + '">Undo merge</button>' : "") + "</div>";
    });
    return h + '<div class="hint">' + (m.some(function (o) { return o.merge_id; }) ? "A merge can be undone for 30 seconds. " : "") +
      "Everything from them is on this card; nothing was deleted.</div>";
  }
  function unmerge(btn) {
    var mid = btn.getAttribute("data-mid"), name = btn.getAttribute("data-mname") || "That record";
    askModal("Undo this merge?", "<b>" + esc(name) + "</b> becomes a separate contact again. Nothing is lost.",
      [{ label: "Cancel", safe: true }, { label: "Undo merge", cls: "primary", fn: function () {
        post("/m/api/contacts/merges/" + mid + "/undo").then(function () {
          toast("ok", "Merge undone", name + " is a separate contact again.");
          return refresh();
        }).catch(function () { toast("bad", "Could not undo", "The 30 seconds are over, so this merge stays."); return refresh(); });
      } }]);
  }
  function conversationsBlock(c) {
    if (!c.waiting.length && !c.recent.length) return "";
    var seen = {}, h = '<div class="fsec">Conversations</div>';
    c.waiting.forEach(function (w) {
      seen[w.id] = true;
      h += '<a class="oppline due" href="/messages/' + w.id + '" title="Open this message"><span class="olt">' + esc(w.subject || "(no subject)") +
        '</span><span class="olm">Needs you' + (w.date ? " · " + esc(fmtDay(w.date)) : "") + '</span><span class="olo">Open</span></a>';
    });
    c.recent.forEach(function (m) {
      if (seen[m.id]) return;
      h += '<a class="oppline" href="/messages/' + m.id + '" title="Open this message"><span class="olt">' + esc(m.subject || "(no subject)") +
        '</span><span class="olm">' + (m.direction === "sent" ? "You wrote" : "They wrote") + " · " + esc(fmtDay(m.date)) +
        '</span><span class="olo">Open</span></a>';
    });
    return h;
  }

  function viewFields(c) {
    var rows = [], h = "";
    if (c.job_title) h += '<div class="vsub">' + esc(c.job_title) + "</div>";
    if (c.org) rows.push(row("Company", '<a href="#" data-open="' + c.org.id + '">' + esc(c.org.name) + "</a>"));
    else if (c.company) rows.push(row("Company", esc(c.company)));
    if (c.location) rows.push(row("Location", esc(c.location)));
    if (c.emails.length) rows.push(row("Email", c.emails.map(function (e) {
      var lab = (c.email_labels || {})[e];
      return '<div><a href="mailto:' + esc(e) + '">' + esc(e) + "</a>" + (lab ? ' <span class="vtag">' + esc(lab) + "</span>" : "") + "</div>";
    }).join(""), "multi"));
    if (c.phone) rows.push(row("Phone", c.phone.split(",").map(function (p) { p = p.trim(); return p ? '<div><a href="tel:' + esc(p.replace(/[^\d+]/g, "")) + '">' + esc(p) + "</a></div>" : ""; }).join(""), "multi"));
    if (c.links.length) rows.push(row("Links", c.links.map(function (v) {
      return '<div><a href="' + esc(v) + '" target="_blank" rel="noopener">' + esc(v.replace(/^https?:\/\//, "")) + "</a></div>";
    }).join(""), "multi"));
    var tags = (c.tags || []).map(function (t) { return '<span class="vtag"' + (tagColor(t) ? ' data-color="' + esc(tagColor(t)) + '"' : "") + ">" + esc(t) + "</span>"; });
    if (c.kind && c.kind !== "unknown") tags.unshift('<span class="vtag">' + esc(c.kind) + "</span>");
    if (c.confirmed) tags.push('<span class="vtag on">confirmed</span>');
    if (tags.length) rows.push(row("Filed", tags.join("")));
    (c.cf || []).forEach(function (f) { if (f.value) rows.push(row(esc(f.label), cfView(f), "multi")); });
    if (!c.hidden) {
      var note = noteOf(c.follow_up);
      rows.push(row("Reminder", '<div class="vrem"><input type="date" id="f_follow_up" data-datebox="1" value="' + esc(dueDate(c.follow_up)) +
        '" aria-label="Reminder date">' +
        (c.follow_up ? '<button type="button" class="fixb" data-act="clear-reminder">Clear</button>' : "") +
        '<span class="at">' + (note ? "“" + esc(note) + "” · " : "") + esc(reminderHint(c.follow_up)) + "</span></div>", "multi"));
    }
    if (c.notes) rows.push(row("Notes", linkifyNotes(c.notes), "multi"));
    h += rows.length ? '<dl class="vdl">' + rows.join("") + "</dl>" :
      '<div class="vempty">Nothing recorded yet beyond the name. Press Edit to fill it in.</div>';
    return h;
  }

  function cfView(f) {
    var v = f.value;
    if (f.type === "link" && /^https?:\/\/\S+$/i.test(v)) return '<div><a href="' + esc(v) + '" target="_blank" rel="noopener">' + esc(v.replace(/^https?:\/\//, "")) + "</a></div>";
    if (f.type === "phone") return '<div><a href="tel:' + esc(v.replace(/[^\d+]/g, "")) + '">' + esc(v) + "</a></div>";
    return "<div>" + esc(v) + "</div>";
  }
  function cfInput(f, c) {
    var key = "cf_" + f.id, changed = draft[key] !== undefined, v = changed ? draft[key] : (f.value || "");
    var id = "f_" + key, input;
    if (f.type === "choice") {
      input = '<select id="' + id + '" data-field="' + key + '"><option value="">—</option>' + f.choices.map(function (o) {
        return '<option value="' + esc(o) + '"' + (o === v ? " selected" : "") + ">" + esc(o) + "</option>";
      }).join("") + "</select>";
    } else {
      var kind = { date: ' type="date"', link: ' type="url" placeholder="https://…" maxlength="300"', phone: ' type="tel" maxlength="40"' }[f.type] || ' maxlength="500"';
      input = '<input id="' + id + '" data-field="' + key + '"' + kind + ' value="' + esc(v) + '">';
    }
    return '<div class="f' + (changed ? " changed" : "") + '"><label for="' + id + '">' + esc(f.label) + "</label>" + input + "</div>";
  }
  function field(key, label, value, hint, type, extra) {
    var changed = draft[key] !== undefined, v = changed ? draft[key] : (value == null ? "" : value);
    var common = 'id="f_' + key + '" data-field="' + key + '"' + (extra ? " " + extra : "");
    var input = type === "textarea" ? "<textarea " + common + ">" + esc(v) + "</textarea>" : "<input " + common + ' value="' + esc(v) + '">';
    return '<div class="f' + (changed ? " changed" : "") + '"><label for="f_' + key + '">' + label + "</label>" + input +
      (hint ? '<div class="hint">' + hint + "</div>" : "") + "</div>";
  }
  /* Tags: your own list as buttons to switch on and off; a new name typed here is added to your list when you save. */
  function curTags(c) {
    var v = draft.tags !== undefined ? draft.tags : (c.tags || []).join(", ");
    return v.split(",").map(function (t) { return t.trim(); }).filter(Boolean);
  }
  function tagPicker(c) {
    var on = curTags(c), onKeys = on.map(function (t) { return t.toLowerCase(); });
    var names = ((D && D.tag_list) || []).map(function (t) { return t.name; });
    on.forEach(function (t) { if (names.map(function (n) { return n.toLowerCase(); }).indexOf(t.toLowerCase()) < 0) names.push(t); });
    var chips = names.map(function (n) {
      var isOn = onKeys.indexOf(n.toLowerCase()) > -1, col = tagColor(n);
      return '<button type="button" class="tagchip' + (isOn ? " on" : "") + '" data-tagpick="' + esc(n) + '" aria-pressed="' + isOn + '"' +
        (col ? ' data-color="' + esc(col) + '"' : "") + ">" + esc(n) + "</button>";
    }).join("");
    return '<div class="f' + (draft.tags !== undefined ? " changed" : "") + '"><label for="f_tags_new">Tags</label>' +
      '<div class="tagpick" role="group" aria-label="Your tags">' + (chips || '<span class="hint">No tags yet.</span>') + "</div>" +
      '<div class="tagnew"><input id="f_tags_new" maxlength="40" autocomplete="off" placeholder="New tag" aria-label="New tag">' +
      '<button type="button" class="btn" data-act="add-tag">Add</button></div>' +
      '<div class="hint">Press a tag to switch it on or off. Rename, recolour or merge tags in Settings > Contacts.</div></div>';
  }
  function setTags(list) {
    var v = list.join(", ");
    if (v === (detail.tags || []).join(", ")) delete draft.tags; else draft.tags = v;
  }
  function toggleTag(name) {
    var cur = curTags(detail), k = name.toLowerCase();
    var has = cur.some(function (t) { return t.toLowerCase() === k; });
    setTags(has ? cur.filter(function (t) { return t.toLowerCase() !== k; }) : cur.concat([name]));
    drawContact();
    var b = Array.prototype.filter.call(document.querySelectorAll("[data-tagpick]"), function (x) { return x.getAttribute("data-tagpick") === name; })[0];
    if (b) b.focus();
  }
  function addTag() {
    var i = $("f_tags_new"), name = (i.value || "").replace(/[,;\n]/g, " ").trim().slice(0, 40);
    if (!name) { i.focus(); return; }
    var cur = curTags(detail);
    if (!cur.some(function (t) { return t.toLowerCase() === name.toLowerCase(); })) setTags(cur.concat([name]));
    drawContact();
    var n = $("f_tags_new"); if (n) n.focus();
  }
  /* ---- addresses: a row per address with a free-text label (personal / business / anything), the primary first
     (the Mac's addressField, commitAddresses, makePrimary, removeAddress). The rows are the state while the card is open. ---- */
  var ADDR = [], ADDR_KEY = null;
  function lowerTrim(v) { return String(v == null ? "" : v).trim().toLowerCase(); }
  function initAddr(c) {
    var lab = c.email_labels || {};
    ADDR = (c.emails || []).map(function (a) { return { a: a, t: lab[a] || "" }; });
    if (!ADDR.length) ADDR = [{ a: "", t: "" }];
    ADDR_KEY = String(c.id);
  }
  function addrDom() {
    return Array.prototype.map.call(document.querySelectorAll("#addrList .arow"), function (r) {
      return { a: r.querySelector(".aaddr").value.trim(), t: r.querySelector(".atag").value.trim() };
    });
  }
  /* Blanks and repeats are dropped on the way to the draft, not while typing; a row holding two addresses becomes two. */
  function addrCommit(rows) {
    var seen = {}, kept = [];
    rows.forEach(function (r) {
      String(r.a).split(/[,;]+/).forEach(function (x) {
        var k = lowerTrim(x);
        if (!k || seen[k]) return;
        seen[k] = 1; kept.push({ a: k, t: r.t });
      });
    });
    var labels = {};
    kept.forEach(function (r) { if (r.t) labels[r.a] = r.t.replace(/\s+/g, " ").slice(0, 40); });
    var emails = kept.map(function (r) { return r.a; }).join("\n");
    if (emails === (detail.emails || []).join("\n")) delete draft.emails; else draft.emails = emails;
    var was = detail.email_labels || {}, same = Object.keys(labels).length === Object.keys(was).length &&
      Object.keys(labels).every(function (k) { return was[k] === labels[k]; });
    if (same) delete draft.email_labels; else draft.email_labels = JSON.stringify(labels);
    var box = $("f_addresses");
    if (box) box.classList.toggle("changed", draft.emails !== undefined || draft.email_labels !== undefined);
    updateDrawerState();
  }
  function addressesChanged() { ADDR = addrDom(); addrCommit(ADDR); }
  function addrAdd() { ADDR = addrDom().concat([{ a: "", t: "" }]); addrCommit(ADDR); drawContact(); var b = document.querySelectorAll("#addrList .aaddr"); if (b.length) b[b.length - 1].focus(); }
  function addrDrop(i) { ADDR = addrDom(); if (ADDR.length < 2) return; ADDR.splice(i, 1); addrCommit(ADDR); drawContact(); }
  function addrPrimary(i) { ADDR = addrDom(); if (i <= 0 || i >= ADDR.length) return; ADDR.unshift(ADDR.splice(i, 1)[0]); addrCommit(ADDR); drawContact(); }
  function addressField(c, isNew) {
    if (ADDR_KEY !== String(c.id)) initAddr(c);
    var rows = ADDR, only = rows.length === 1, changed = draft.emails !== undefined || draft.email_labels !== undefined;
    var seen = { personal: "personal", business: "business" };
    ((c.label_suggest) || []).concat(rows.map(function (r) { return r.t; })).forEach(function (t) { if (t) seen[String(t).toLowerCase()] = seen[String(t).toLowerCase()] || t; });
    var sugg = Object.keys(seen).map(function (k) { return seen[k]; }).sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : 1; });
    var hint = rows[0].a ? "The primary is the address a reply goes to. Tag them anything you like \u2014 what you type here is suggested on every other contact."
      : (isNew ? "Optional, but then give it a name." : "Empty. Type one if you know it.");
    return '<div class="f' + (changed ? " changed" : "") + '" id="f_addresses"><label>Addresses</label><div id="addrList">' + rows.map(function (r, i) {
      return '<div class="arow"><input class="aaddr" type="email" value="' + esc(r.a) + '" placeholder="name@example.com" maxlength="320" autocomplete="off" spellcheck="false">' +
        '<input class="atag" list="tagsuggest" value="' + esc(r.t) + '" placeholder="tag" maxlength="40">' +
        '<button type="button" class="amini' + (i === 0 ? " on" : "") + '" data-act="addr-primary" data-i="' + i + '"' + (i === 0 ? " disabled" : "") +
        ' title="' + (i === 0 ? "This is the primary address" : "Use this one first instead") + '">primary</button>' +
        '<button type="button" class="amini drop" data-act="addr-drop" data-i="' + i + '"' + (only ? " disabled" : "") +
        ' title="' + (only ? "The last row stays; clear it instead" : "Remove this address") + '">&times;</button></div>';
    }).join("") + '</div><datalist id="tagsuggest">' + sugg.map(function (t) { return '<option value="' + esc(t) + '">'; }).join("") + "</datalist>" +
      '<button type="button" class="btn aadd" data-act="addr-add">+ Add an address</button><div class="hint">' + hint + "</div></div>";
  }
  function editFields(c) {
    var kind = draft.kind !== undefined ? draft.kind : c.kind;
    var isNew = c.id === null;
    var h = '<div class="fsec">Who</div>';
    h += field("name", "Name", c.name);
    h += '<div class="frow">' + field("job_title", "Job title", c.job_title, null, null, 'maxlength="200"') +
      field("org_name", "Company", c.company, null, null, 'maxlength="320"') + "</div>";
    h += field("location", "Location", c.location, null, null, 'placeholder="City, country" maxlength="200"');
    h += '<div class="frow"><div class="f' + (draft.kind !== undefined ? " changed" : "") + '"><label for="f_kind">Kind</label>' +
      '<select id="f_kind" data-field="kind">' + ["person", "organisation", "unknown"].map(function (k) {
        return '<option value="' + k + '"' + (k === kind ? " selected" : "") + ">" + (k === "unknown" ? "not sure yet" : k) + "</option>";
      }).join("") + "</select></div></div>";
    h += '<div class="fsec">How to reach them</div>';
    h += addressField(c, isNew);
    h += field("phone", "Phone", c.phone, "Comma separated. Reformatted when you leave the box.", null, 'maxlength="100"');
    h += field("links", "Links", c.links.join("\n"), "One web address per line. A web address typed in Notes moves here when you save.", "textarea");
    h += '<div class="fsec">Filing</div>';
    h += tagPicker(c);
    h += field("follow_up", "Reminder", c.follow_up, "Start with a date, like 2026-11-21, to see it become due.");
    var on = draft.confirmed !== undefined ? draft.confirmed === "1" : !!c.confirmed;
    h += '<div class="f' + (draft.confirmed !== undefined ? " changed" : "") + '"><label>Confirmed</label>' +
      '<button type="button" class="btn' + (on ? " on" : "") + '" id="f_confirmed" data-act="toggle-confirmed" aria-pressed="' + on + '">' +
      (on ? "&#10003; Confirmed" : "Mark as confirmed") + '</button><div class="hint" id="f_confirmed_hint">' +
      (on ? "You have verified this contact. Press again to withdraw that."
          : "Press this once you have checked the person yourself. Mailroom never sets it.") + "</div></div>";
    if ((c.cf || []).length) h += '<div class="fsec">More about them</div>' + c.cf.map(function (f) { return cfInput(f, c); }).join("");
    h += '<div class="fsec">Notes</div>';
    h += field("notes", "Notes", c.notes, null, "textarea");
    return h;
  }

  function drawContact() {
    var c = detail;
    if (!c) return;
    var isNew = c.id === null;
    $("dTitle").textContent = isNew ? "New contact" : contactLabel(c);
    if (mode !== "edit") ADDR_KEY = null;
    var html = mode === "edit" ? editFields(c) : viewFields(c);
    if (mode !== "edit") {
      if (!c.hidden) html += oppsBlock(c);
      var seen = (c.first || c.last) ? (c.first ? fmtDay(c.first) : "?") + " \u2192 " + (c.last ? fmtDay(c.last) : "?") : "\u2014";
      var more = (c.emails || []).slice(1).join(", ");
      html += '<div class="ro"><b>From your mail</b><dl class="rodl">' +
        "<dt>seen</dt><dd>" + esc(seen) + "</dd>" +
        "<dt>messages</dt><dd>" + c.msg_in + " from them, " + c.msg_out + " to them</dd>" +
        "<dt>alt addresses</dt><dd>" + (esc(more) || "\u2014") + "</dd>" +
        (c.imported_from ? "<dt>source</dt><dd>" + esc(c.imported_from) + "</dd>" : "") + "</dl></div>";
      if (!c.hidden) html += mergedBlock(c) + conversationsBlock(c);
    }
    if (isNew) { /* nothing to remove yet */ }
    else if (c.hidden) html += '<button type="button" class="btn cundel" data-act="show-one">Restore contact</button>';
    else if (mode !== "edit") html += '<button type="button" class="cdel" data-act="hide-one" title="Takes it out of your contacts. Undo is in the toast.">Not a contact</button>';
    $("dBody").innerHTML = html;
    Array.prototype.forEach.call($("dBody").querySelectorAll("[data-color]"), function (n) {   // a tag's own colour (CSP allows style set from script)
      n.style.setProperty("--tagc", n.getAttribute("data-color"));
    });
    updateDrawerState();
  }
  function updateDrawerState() {
    var n = Object.keys(draft).length, editing = mode === "edit";
    $("dEdit").hidden = editing || !detail || detail.hidden || detail.id === null;
    $("dFoot").hidden = !editing;
    $("dSave").disabled = n === 0;
    $("dRevert").textContent = n ? "Discard changes" : (detail && detail.id === null ? "Start over" : "Revert to stored");
    $("dState").textContent = editing ? (n ? n + " unsaved " + (n === 1 ? "change" : "changes") : "no changes yet") : "";
  }
  function enterEdit() { mode = "edit"; draft = {}; ADDR_KEY = null; drawContact(); var f = $("f_name"); if (f) f.focus(); }
  function revertContact() { draft = {}; ADDR_KEY = null; drawContact(); }

  function formValue(key) { var e = $("f_" + key); return e ? e.value : ""; }
  function stored(key) {
    var c = detail;
    if (key === "org_name") return c.company;
    if (key === "links") return c.links.join("\n");
    if (key === "tags") return (c.tags || []).join(", ");
    if (key.indexOf("cf_") === 0) { var f = (c.cf || []).filter(function (x) { return "cf_" + x.id === key; })[0]; return f ? f.value : ""; }
    if (key === "confirmed") return c.confirmed ? "1" : "0";
    if (key === "emails") return (c.emails || []).join("\n");
    return c[key] || "";
  }
  function onField(e) {
    var key = e.target.getAttribute("data-field");
    if (!key) return;
    var v = e.target.value;
    if (v.replace(/\r\n/g, "\n").trim() === String(stored(key)).trim()) delete draft[key]; else draft[key] = v;
    var f = e.target.closest(".f");
    if (f) f.classList.toggle("changed", draft[key] !== undefined);
    updateDrawerState();
  }

  /* ---- phone numbers: the Mac's formatPhone, applied when you leave the box; the box holds a comma-separated list ---- */
  var NL_AREA2 = "10 13 15 20 23 24 26 30 33 35 36 38 40 43 45 46 50 53 55 58 70 71 72 73 74 75 76 77 78 79".split(" ");
  var PHONE_CC = ["351", "44", "49", "31", "32", "33", "34", "1"];
  var PHONE_GROUPS = {
    "351": function () { return [3, 3, 3]; },
    "31": function (n) { return n[0] === "6" ? [1, 2, 2, 2, 2] : (NL_AREA2.indexOf(n.slice(0, 2)) > -1 ? [2, 3, 4] : [3, 3, 3]); },
    "44": function () { return [4, 3, 3]; }, "49": function () { return [3, 3, 4]; }, "32": function () { return [3, 2, 2, 2]; },
    "33": function () { return [1, 2, 2, 2, 2]; }, "34": function () { return [3, 3, 3]; }, "1": function () { return [3, 3, 4]; } };
  function formatPhone(raw) {
    var s = String(raw == null ? "" : raw).trim();
    if (!s) return "";
    var m = s.match(/(?:\s|^)(?:ext|x|toestel)\.?\s*(\d{1,6})\s*$/i);
    var ext = m ? m[1] : "";
    var d = (m ? s.slice(0, m.index) : s).replace(/[^\d+]/g, "");
    if (d.slice(0, 2) === "00") d = "+" + d.slice(2);
    d = d[0] === "+" ? "+" + d.slice(1).replace(/\+/g, "") : d.replace(/\+/g, "");
    if (!d.replace(/\+/g, "")) return s;
    var out;
    if (d[0] === "+") {
      var rest = d.slice(1), cc = null;
      for (var i = 0; i < PHONE_CC.length; i++) if (rest.indexOf(PHONE_CC[i]) === 0) { cc = PHONE_CC[i]; break; }
      if (cc) {
        var n = rest.slice(cc.length).replace(/^0+/, ""), parts = [], at = 0, shape = PHONE_GROUPS[cc](n);
        for (var g = 0; g < shape.length; g++) { if (at >= n.length) break; parts.push(n.slice(at, at + shape[g])); at += shape[g]; }
        if (at < n.length) parts.push(n.slice(at));
        out = "+" + cc + " " + parts.filter(Boolean).join(" ");
      } else out = "+" + rest.replace(/(\d{3})(?=\d)/g, "$1 ");
    } else out = d.replace(/^(0\d)(\d+)$/, "$1 $2").replace(/^(\d{3,4})(\d+)$/, "$1 $2");
    return out.replace(/\s+/g, " ").trim() + (ext ? " ext " + ext : "");
  }
  function formatPhones(v) { return String(v || "").split(",").map(formatPhone).filter(Boolean).join(", "); }

  /* Web addresses typed into the notes move to the end of Links when you save, once; the rest of the note stays as typed. */
  var NOTE_URL = /\b(?:https?:\/\/|www\.)[^\s<>"'()]+[^\s<>"'().,;:!?]/gi;
  function notesToLinks(fields, base) {
    if (typeof fields.notes !== "string") return;
    var found = fields.notes.match(NOTE_URL);
    if (!found) return;
    var had = (fields.links !== undefined ? fields.links.split("\n") : (base && base.links) || []).map(function (x) { return x.trim(); }).filter(Boolean);
    found.forEach(function (u) { u = /^www\./i.test(u) ? "https://" + u : u; if (had.indexOf(u) < 0) had.push(u); });
    fields.links = had.join("\n");
    fields.notes = fields.notes.replace(NOTE_URL, "").replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").replace(/[ \t]{2,}/g, " ").trim();
  }

  function applySaved(r, text, title) {
    detail = r.contact; draft = {}; mode = "view";
    drawContact();
    return load().then(function () {
      toast("ok", title || "Saved", text || "Saved.", [["Undo", function () {
        post(r.undo).then(function () { return openContact(CUR, true); }).then(load).catch(failed);
      }]]);
    });
  }
  function saveContact() {
    if (!Object.keys(draft).length) { mode = "view"; drawContact(); return Promise.resolve(true); }
    var id = CUR;
    notesToLinks(draft, detail);
    if (id === null) return createContact();
    /* Resolves true when saved, false when not: on failure the draft and the panel stay as they are. */
    return post("/m/api/contacts/" + id + "/edit", draft).then(function (r) { return applySaved(r).then(function () { return true; }); })
      .catch(function (e) { failed(e); return false; });
  }
  /* "+ New contact": nothing exists until Save. On a refusal the form, the panel and what was typed stay. */
  function blankContact() {
    return { id: null, name: "", email: "", emails: [], company: "", job_title: "", kind: "unknown", location: "", tags: [], notes: "",
      follow_up: "", phone: "", links: [], confirmed: false, hidden: false, projects: [], archived_projects: [], waiting: [], recent: [],
      msg_in: 0, msg_out: 0, org: null,
      cf: ((D && D.fields) || []).map(function (f) { return { id: f.id, label: f.label, type: f.type, choices: f.choices, value: "" }; }) };
  }
  function newContact() {
    closeNewMenu();
    var go = function () {
      CUR = null; detail = blankContact(); mode = "edit"; draft = {}; ADDR_KEY = null;
      drawContact(); openDrawer(); renderCrm();
      var f = $("f_name"); if (f) f.focus();
    };
    if (newFormDirty()) { askDiscardNew(go); return; }
    if (mode === "edit" && Object.keys(draft).length) { saveContact().then(function (ok) { if (ok !== false) go(); }); return; }
    go();
  }
  function createContact() {
    notesToLinks(draft, detail);
    var sent = JSON.parse(JSON.stringify(draft));
    return post("/m/api/contacts/new", sent).then(function (r) {
      /* Saved. Only now is the form cleared; a failed reload below still counts as success. */
      CUR = null; detail = null; draft = {}; mode = "view";
      var undone = false;
      toast("ok", "Added", "The contact is in your list.", [["Undo", function () {
        post(r.undo).then(function () {
          undone = true;
          if (CUR === r.id) closeContact(true);      // never close a different panel or drop its draft
          return load();
        }).catch(failed);
      }]]);
      var retried = false;
      function show() {
        return load().then(function () { return openContact(r.id); });
      }
      return show().catch(function () {
        if (!retried) { retried = true; setTimeout(function () { if (!undone && CUR === null) show().catch(function () {}); }, 2000); }
      }).then(function () { return true; });
    }, function (e) { failed(e); return false; });
  }
  function toggleConfirmed() {
    var c = detail, was = draft.confirmed !== undefined ? draft.confirmed === "1" : !!c.confirmed;
    var v = was ? "0" : "1";
    if (v === stored("confirmed")) delete draft.confirmed; else draft.confirmed = v;
    drawContact();
  }
  function closeNewMenu() { var m = $("newMenu"), b = $("newBtn"); if (m) m.hidden = true; if (b) b.setAttribute("aria-expanded", "false"); }
  /* Reminder: writes straight through, no Save (the Mac does the same). */
  function setReminder(value) {
    if (!detail || value === detail.follow_up) return;
    post("/m/api/contacts/" + CUR + "/edit", { follow_up: value }).then(function (r) {
      var day = dueDate(value);
      return applySaved(r, contactLabel(r.contact) + (day ? " — " + day + ", " + whenText(day) : ". No date on them now."),
        value ? "Reminder set" : "Reminder cleared");
    }).catch(function (e) { failed(e); drawContact(); });             // the box goes back to what is stored
  }

  function hideOne() {
    var c = detail;
    askModal("Remove " + contactLabel(c) + "?",
      "They disappear from your contacts and Mailroom will not add their addresses again. Nothing is deleted from your mail. " +
      "Undo is in the toast that follows, and they stay under the <b>Not a contact</b> filter.",
      [{ label: "Remove contact", cls: "danger", fn: function () { doHide([c.id]); } }, { label: "Cancel", safe: true }]);
  }
  function showOne() {
    var id = CUR;
    post("/m/api/contacts/" + id + "/show").then(function (r) {
      toast("ok", "Restored", contactLabel(detail) + " is back in your contacts.", [["Undo", function () {
        post(r.undo).then(function () { closeContact(true); return load(); }).catch(failed);
      }]]);
      return load().then(function () { return openContact(id, true); });
    }).catch(failed);
  }
  window.addEventListener("beforeunload", function (e) { if (newFormDirty()) { e.preventDefault(); e.returnValue = ""; } });
  /* ---- events ---- */
  document.addEventListener("click", function (e) {
    var t = e.target;
    var m = t.closest("[data-modal]");
    if (m) { modalPick(parseInt(m.getAttribute("data-modal"), 10)); return; }
    if (t.id === "mscrim") { closeModal(); return; }
    if (t.id === "scrim") { closeContact(); return; }
    var s = t.closest("[data-sort]");
    if (s) { sortBy(s.getAttribute("data-sort")); return; }
    var o = t.closest("[data-open]");
    if (o) { e.preventDefault(); guardedOpen(parseInt(o.getAttribute("data-open"), 10)); return; }
    var tp = t.closest("[data-tagpick]");
    if (tp) { toggleTag(tp.getAttribute("data-tagpick")); return; }
    var pa = t.closest("[data-pact]");
    if (pa) { personAct(pa.getAttribute("data-pact"), pa.getAttribute("data-pid")); return; }
    var a = t.closest("[data-act]");
    if (a) {
      var act = a.getAttribute("data-act");
      ({ "bulk-confirm": function () { bulkConfirm(true); }, "bulk-unconfirm": function () { bulkConfirm(false); },
        "new-contact": newContact, "toggle-confirmed": toggleConfirmed, "bulk-tag": bulkTag, "bulk-merge": bulkMerge, unmerge: function () { unmerge(a); }, "bulk-hide": bulkHide, "bulk-restore": bulkRestore,
        "bulk-clear": clearPick, "hide-one": hideOne, "show-one": showOne,
        "add-tag": addTag, "addr-add": addrAdd, "addr-primary": function () { addrPrimary(parseInt(a.getAttribute("data-i"), 10)); },
        "addr-drop": function () { addrDrop(parseInt(a.getAttribute("data-i"), 10)); }, "clear-reminder": function () { setReminder(""); } }[act] || function () {})();
      return;
    }
    if (t.closest("#newBtn")) {
      var m = $("newMenu"), open = m.hidden;
      m.hidden = !open; $("newBtn").setAttribute("aria-expanded", open ? "true" : "false");
      if (open) { var first = m.querySelector("button,a"); if (first) first.focus(); }
      return;
    }
    if (!t.closest("#newMenu")) closeNewMenu();
    if (t.matches && t.matches("input[type=date]") && t.showPicker) { try { t.showPicker(); } catch (x) { /* not allowed here: the box still works by keyboard */ } }
    if (t.closest("#shuffle")) { reshuffle(true); return; }
    if (t.closest("#dEdit")) { enterEdit(); return; }
    if (t.closest("#dSave")) { saveContact(); return; }
    if (t.closest("#dRevert")) { revertContact(); return; }
    if (t.closest("#dClose")) { closeContact(); return; }
    if (t.closest(".pickcell") || t.closest("[data-pickall]")) return;
    var r = t.closest("[data-row]");
    if (r) { var id = parseInt(r.getAttribute("data-row"), 10); if (id !== CUR) { guardedOpen(id); } }
  });
  function guardedOpen(id) {
    if (newFormDirty()) { askDiscardNew(function () { openContact(id); }); return; }
    if (mode === "edit" && Object.keys(draft).length) saveContact().then(function (ok) { if (ok !== false) openContact(id); }); else openContact(id);
  }
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.matches("[data-pick]")) { pick(parseInt(t.getAttribute("data-pick"), 10), t.checked); return; }
    if (t.matches("[data-pickall]")) { pickAll(t.checked); return; }
    if (t.id === "filter" || t.id === "ftag") { renderCrm(); return; }
    if (t.id === "f_follow_up" && mode !== "edit") {      // the date box keeps the words after the date
      var note = detail ? noteOf(detail.follow_up) : "";
      setReminder(t.value ? t.value + (note ? " " + note : "") : note);
      return;
    }   // in edit it is just part of the draft
    if (t.id === "f_phone") { t.value = formatPhones(t.value); }
    if (t.matches("[data-field]")) onField(e);
  });
  document.addEventListener("input", function (e) {
    if (e.target.id === "q") renderCrm();
    else if (e.target.closest && e.target.closest("#addrList")) addressesChanged();
    else if (e.target.matches && e.target.matches("[data-field]")) onField(e);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      if (!$("newMenu").hidden) { closeNewMenu(); $("newBtn").focus(); }
      else if ($("modal").classList.contains("on")) closeModal();
      else if ($("panel").classList.contains("on")) {
        if (mode === "edit" && detail && detail.id !== null) {       // one step back to the view first, saving what was typed
          if (Object.keys(draft).length) saveContact(); else { mode = "view"; drawContact(); }
        } else closeContact();
      }
    } else if (e.key === "e" && !e.metaKey && !e.ctrlKey && !e.altKey && $("panel").classList.contains("on") && mode !== "edit" &&
               detail && detail.id !== null && !detail.hidden && !/^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test((e.target.tagName || ""))) {
      e.preventDefault(); enterEdit();
    } else if (e.key === "Enter" && e.target.id === "f_tags_new") {
      e.preventDefault(); addTag();
    } else if (e.key === "Enter" && e.target.matches && e.target.matches("[data-row]")) {
      guardedOpen(parseInt(e.target.getAttribute("data-row"), 10));
    }
  });

  /* The page header is sticky and wraps on narrow windows: the column header sits below its measured height. */
  function syncHeaderOffset() {
    var h = document.querySelector("header");
    if (h) document.documentElement.style.setProperty("--hdr", h.getBoundingClientRect().height + "px");
  }
  window.addEventListener("resize", syncHeaderOffset);
  window.addEventListener("load", syncHeaderOffset);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(syncHeaderOffset);
  syncHeaderOffset();
  var lastPick = Date.now();
  document.addEventListener("visibilitychange", function () {      // new people appear without a reload, at most once a minute
    if (!document.hidden && Date.now() - lastPick > 60000) { lastPick = Date.now(); if (!newFormDirty() && !(mode === "edit" && Object.keys(draft).length)) load(); }
  });
  load();
})();
