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
      if (!r.ok) throw new Error("http " + r.status);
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
    setTimeout(drop, ms || (kind.indexOf("bad") > -1 ? 12000 : 8000));
  }
  function failed() { toast("bad", "That did not work", "Nothing was changed. Try again."); }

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
    var d = new Date();
    return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
  }
  /* A follow-up is free text; when it starts with a date (2026-11-21 call about ...) it can be due. */
  function dueDate(text) { var m = /^(\d{4}-\d{2}-\d{2})/.exec(text || ""); return m ? m[1] : ""; }
  function isDue(text) { var d = dueDate(text); return !!d && d <= todayIso(); }
  function daysUntil(date) {
    var p = date.split("-").map(Number);
    var then = new Date(p[0], p[1] - 1, p[2]), now = new Date();
    now.setHours(0, 0, 0, 0);
    return Math.round((then - now) / 86400000);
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
    if (!text) return "Empty. Start with a date, like 2026-11-21, and it shows as due on that day.";
    var w = whenText(text);
    return w ? "Due " + w + "." : "No date at the start, so it never shows as due.";
  }
  function fmtDay(v) {
    var d = new Date(String(v).slice(0, 10) + "T12:00:00");
    return isNaN(d) ? String(v).slice(0, 10) : d.toLocaleDateString(undefined,
      { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
  }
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
        if (open) openContact(open);
        return;
      }
      renderCrm();
    }).catch(function () { $("crmLede").textContent = "Could not load. Reload the page."; });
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
    name: function (c) { return (c.name || c.company) ? contactLabel(c).toLowerCase() : LAST; },
    co: function (c) { return (c.company || LAST).toLowerCase(); },
    ad: function (c) { return (c.email || LAST).toLowerCase(); },
    st: function (c) { return -(Date.parse(c.last) || 0); },
    rem: function (c) { return c.follow_up || LAST; }
  };
  function sorter() {
    var key = SORT_KEYS[SORT.key] || SORT_KEYS.name, shuffled = SORT.key === "shuffle";
    return function (a, b) {
      var x = key(a), y = key(b);
      if (x < y) return -SORT.dir;
      if (x > y) return SORT.dir;
      return shuffled ? 0 : SORT_KEYS.name(a).localeCompare(SORT_KEYS.name(b));
    };
  }
  function sortBy(key) { SORT = SORT.key === key ? { key: key, dir: -SORT.dir } : { key: key, dir: 1 }; renderCrm(); }

  function matchesQuery(c, q) {
    if (!q) return true;
    var hay = [c.name, c.company, c.location, c.email, c.notes, c.follow_up, c.job_title].concat(c.emails || []).concat(c.tags || [])
      .filter(Boolean).join(" ").toLowerCase();
    return hay.indexOf(q) > -1;
  }
  function passesFilter(c, f) {
    if (f === "hidden") return c.hidden;
    if (c.hidden) return false;
    if (f === "person" || f === "organisation" || f === "unknown") return c.kind === f;
    if (f === "imported") return c.imported;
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
    sel.innerHTML = '<option value="">Any tag</option><option value="none">No tag set</option>' +
      D.tags.map(function (t) { return '<option value="' + esc(t) + '">' + esc(t) + "</option>"; }).join("");
    sel.value = keep;
    if (sel.value !== keep) sel.value = "";
  }
  function remindersShowing() { var v = $("filter").value; return v === "due" || v === "followup"; }

  function colHead() {
    var rem = remindersShowing();
    function th(key, label, cls) {
      var on = SORT.key === key;
      return '<button type="button" class="so' + (on ? " on" : "") + " " + (cls || "") + '" data-sort="' + key +
        '" title="Sort by ' + label.toLowerCase() + '">' + label + ' <span class="ar">' +
        (on ? (SORT.dir > 0 ? "&#9650;" : "&#9660;") : "") + "</span></button>";
    }
    return '<div class="chead"><span><input type="checkbox" class="selbox" id="selAll" data-pickall="1" ' +
      'title="Select everything the filter is showing"></span>' +
      th("name", "Name") + th("co", "Company", "co") + th("ad", "Address") +
      (rem ? th("rem", "Reminder", "rm") : "") + th("st", "Status", "st") + "</div>";
  }

  function renderCrm() {
    if (!D) return;
    var all = D.contacts, total = all.length;
    var withAddr = all.filter(function (c) { return !!c.email; }).length;
    var withRem = all.filter(function (c) { return !!c.follow_up; }).length;
    $("crmLede").innerHTML = "<b>" + plural(total, "contact", "contacts") + ".</b> " + withAddr + " with an address.";
    $("crmSub").textContent = "Only people you have written to and heard back from; newsletters never show here. " +
      "Click any contact to open it. Edits are saved at once and can be undone.";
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
      " · " + withRem + " with a reminder";
    shown.sort(sorter());
    visible = shown.map(function (c) { return c.id; });

    var rem = remindersShowing();
    var list = $("clist");
    list.classList.toggle("withrem", rem);
    list.innerHTML = (shown.length ? colHead() : "") + (shown.length ? shown.map(function (c) {
      var due = isDue(c.follow_up);
      return '<div class="crow' + (CUR === c.id ? " sel" : "") + (c.hidden ? " gone" : "") + '" data-row="' + c.id + '" tabindex="0">' +
        '<label class="pickcell" aria-label="Select ' + esc(contactLabel(c)) + '"><input type="checkbox" class="selbox" data-pick="' +
        c.id + '"' + (SELECTED[c.id] ? " checked" : "") + "></label>" +
        '<span class="nm">' + esc(contactLabel(c)) + "</span>" +
        '<span class="co">' + esc(c.company || "") + "</span>" +
        '<span class="ad' + (c.email ? "" : " none") + '">' + esc(c.email || "no address") + "</span>" +
        (rem ? '<span class="rm' + (due ? " due" : "") + '">' + (c.follow_up ? esc(dueDate(c.follow_up) || c.follow_up) +
          (whenText(c.follow_up) ? " <i>" + esc(whenText(c.follow_up)) + "</i>" : "") : "—") + "</span>" : "") +
        '<span class="st">' + (c.hidden ? '<span class="gone-tag">not a contact</span>' : "") +
        (c.imported ? '<span class="new-tag">imported</span>' : "") +
        (c.tags || []).slice(0, 2).map(function (t) { return '<span class="chat-tag">' + esc(t) + "</span>"; }).join("") +
        (c.ago ? '<span class="tag">' + esc(c.ago) + "</span>" : "") + "</span></div>";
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
    bar.innerHTML = '<span class="n">' + n + " selected</span>" +
      (live ? '<button type="button" class="btn primary" data-act="bulk-tag">Tag ' + live + "</button>" : "") +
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
    askModal("Remove " + plural(ids.length, "contact", "contacts") + "?",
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
  function bulkRestore() {
    var ids = picked().filter(function (c) { return c.hidden; }).map(function (c) { return c.id; });
    ids.reduce(function (p, id) { return p.then(function () { return post("/m/api/contacts/" + id + "/show"); }); }, Promise.resolve())
      .then(function () { SELECTED = {}; toast("ok", "Restored", plural(ids.length, "contact is", "contacts are") + " back in your contacts."); })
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
      else toast("ok", "Merged", plural(others.length + 1, "contact", "contacts") + " are now one. You can undo this for 30 seconds.",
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
    askModal("Tag " + plural(ids.length, "contact", "contacts"),
      "This tag is added to each of them. Tags already there stay." +
      '<input id="mTyped" class="typed" autocomplete="off" spellcheck="false" maxlength="40" placeholder="Tag" aria-label="Tag">',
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
      else toast("ok", "Tagged", "“" + tag + "” added to " + plural(ids.length, "contact", "contacts") + ".", [["Undo", function () { undoAll(undo); }]]);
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
  function closeContact(force) {
    var go = function () {
      CUR = null; detail = null; draft = {}; mode = "view";
      closeDrawer();
      renderCrm();
    };
    if (!force && mode === "edit" && Object.keys(draft).length) { saveContact().then(function (ok) { if (ok !== false) go(); }); return; }   // closing saves, like the Mac
    go();
  }

  function row(label, value, cls) { return '<div class="vrow' + (cls ? " " + cls : "") + '"><dt>' + label + "</dt><dd>" + value + "</dd></div>"; }

  function oppLine(o) {
    var closed = o.stage === "closed";
    var when = o.archived ? "archived" : (!closed && o.due ? "next " + fmtDay(o.due) : "");
    var where = closed ? "Closed" + (o.outcome_name ? " · " + o.outcome_name : "") : o.stage_name;
    var cls = ["oppline"];
    if (o.archived) cls.push("gone"); else if (!closed && o.due && o.due <= todayIso()) cls.push("due");
    return '<a class="' + cls.join(" ") + '" href="/projects/' + o.id + '" title="Open this opportunity">' +
      '<span class="olt">' + esc(o.title || "(unnamed)") + "</span>" +
      '<span class="olm">' + esc(where) + (when ? " · " + esc(when) : "") +
      (o.next_step && !o.archived && !closed ? " — " + esc(o.next_step) : "") + "</span>" +
      '<span class="olo">Open</span></a>';
  }
  function oppsBlock(c) {
    var h = '<div class="fsec row">Pipeline <button type="button" class="fixb" data-act="new-opp" title="A new opportunity with them">+ New</button></div>';
    if (!c.projects.length) h += '<div class="vempty">No opportunity with them' + (c.archived_projects.length ? " on the board" : " yet") + ".</div>";
    h += c.projects.map(oppLine).join("");
    if (c.archived_projects.length) h += '<div class="fsec">Archived · ' + c.archived_projects.length + "</div>" + c.archived_projects.map(oppLine).join("");
    return h;
  }
  function conversationsBlock(c) {
    if (!c.waiting.length && !c.recent.length) return "";
    var seen = {}, h = '<div class="fsec">Conversations</div>';
    c.waiting.forEach(function (w) {
      seen[w.id] = true;
      h += '<a class="oppline due" href="/messages/' + w.id + '" title="Open this message"><span class="olt">' + esc(w.subject || "(no subject)") +
        '</span><span class="olm">Waiting on you' + (w.date ? " · " + esc(fmtDay(w.date)) : "") + '</span><span class="olo">Open</span></a>';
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
      return '<div><a href="mailto:' + esc(e) + '">' + esc(e) + "</a></div>";
    }).join(""), "multi"));
    if (c.phone) rows.push(row("Phone", '<div><a href="tel:' + esc(c.phone.replace(/[^\d+]/g, "")) + '">' + esc(c.phone) + "</a></div>", "multi"));
    if (c.links.length) rows.push(row("Links", c.links.map(function (v) {
      return '<div><a href="' + esc(v) + '" target="_blank" rel="noopener">' + esc(v.replace(/^https?:\/\//, "")) + "</a></div>";
    }).join(""), "multi"));
    var tags = (c.tags || []).map(function (t) { return '<span class="vtag">' + esc(t) + "</span>"; });
    if (c.kind && c.kind !== "unknown") tags.unshift('<span class="vtag">' + esc(c.kind) + "</span>");
    if (tags.length) rows.push(row("Filed", tags.join("")));
    if (!c.hidden) {
      rows.push(row("Reminder", '<div class="vrem"><input type="text" id="f_follow_up" maxlength="2000" value="' + esc(c.follow_up) +
        '" placeholder="2026-11-21 call about it" aria-label="Reminder">' +
        (c.follow_up ? '<button type="button" class="fixb" data-act="clear-reminder">Clear</button>' : "") +
        '<span class="at">' + esc(reminderHint(c.follow_up)) + "</span></div>", "multi"));
    }
    if (c.notes) rows.push(row("Notes", linkifyNotes(c.notes), "multi"));
    h += rows.length ? '<dl class="vdl">' + rows.join("") + "</dl>" :
      '<div class="vempty">Nothing recorded yet beyond the name. Press Edit to fill it in.</div>';
    return h;
  }

  function field(key, label, value, hint, type, extra) {
    var changed = draft[key] !== undefined, v = changed ? draft[key] : (value == null ? "" : value);
    var common = 'id="f_' + key + '" data-field="' + key + '"' + (extra ? " " + extra : "");
    var input = type === "textarea" ? "<textarea " + common + ">" + esc(v) + "</textarea>" : "<input " + common + ' value="' + esc(v) + '">';
    return '<div class="f' + (changed ? " changed" : "") + '"><label for="f_' + key + '">' + label + "</label>" + input +
      (hint ? '<div class="hint">' + hint + "</div>" : "") + "</div>";
  }
  function editFields(c) {
    var kind = draft.kind !== undefined ? draft.kind : c.kind;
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
    h += '<div class="f"><label>Email</label><div class="vrow multi plain"><dd>' +
      (c.emails.length ? c.emails.map(function (e) { return "<div>" + esc(e) + "</div>"; }).join("") : "<div>no address</div>") +
      '</dd></div><div class="hint">Addresses come from your mail and are not edited here.</div></div>';
    h += field("phone", "Phone", c.phone, null, null, 'maxlength="100"');
    h += field("links", "Links", c.links.join("\n"), "One web address per line (https://…).", "textarea");
    h += '<div class="fsec">Filing</div>';
    h += field("tags", "Tags", (c.tags || []).join(", "), "Comma separated.", null, 'maxlength="500"');
    h += field("follow_up", "Reminder", c.follow_up, "Start with a date, like 2026-11-21, to see it become due.");
    h += '<div class="fsec">Notes</div>';
    h += field("notes", "Notes", c.notes, null, "textarea");
    return h;
  }

  function drawContact() {
    var c = detail;
    if (!c) return;
    $("dTitle").textContent = contactLabel(c);
    var html = mode === "edit" ? editFields(c) : viewFields(c);
    if (mode !== "edit") {
      if (!c.hidden) html += oppsBlock(c) + conversationsBlock(c);
      var ro = '<div class="ro"><b>From your mail</b><dl class="rodl">' +
        "<dt>messages</dt><dd>" + c.msg_in + " from them, " + c.msg_out + " to them</dd>" +
        (c.first ? "<dt>first</dt><dd>" + esc(fmtDay(c.first)) + "</dd>" : "") +
        (c.last ? "<dt>latest</dt><dd>" + esc(fmtDay(c.last)) + "</dd>" : "") +
        (c.imported_from ? "<dt>source</dt><dd>" + esc(c.imported_from) + "</dd>" : "") + "</dl></div>";
      html += ro;
    }
    if (c.hidden) html += '<button type="button" class="btn cundel" data-act="show-one">Restore contact</button>';
    else if (mode !== "edit") html += '<button type="button" class="cdel" data-act="hide-one" title="Takes it out of your contacts. Undo is in the toast.">Not a contact</button>';
    $("dBody").innerHTML = html;
    updateDrawerState();
  }
  function updateDrawerState() {
    var n = Object.keys(draft).length, editing = mode === "edit";
    $("dEdit").hidden = editing || !detail || detail.hidden;
    $("dFoot").hidden = !editing;
    $("dSave").disabled = n === 0;
    $("dRevert").textContent = n ? "Discard changes" : "Revert to stored";
    $("dState").textContent = editing ? (n ? n + " unsaved " + (n === 1 ? "change" : "changes") : "no changes yet") : "";
  }
  function enterEdit() { mode = "edit"; draft = {}; drawContact(); var f = $("f_name"); if (f) f.focus(); }
  function revertContact() { draft = {}; drawContact(); }

  function formValue(key) { var e = $("f_" + key); return e ? e.value : ""; }
  function stored(key) {
    var c = detail;
    if (key === "org_name") return c.company;
    if (key === "links") return c.links.join("\n");
    if (key === "tags") return (c.tags || []).join(", ");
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

  function applySaved(r, text) {
    detail = r.contact; draft = {}; mode = "view";
    drawContact();
    return load().then(function () {
      toast("ok", "Saved", text || "Saved.", [["Undo", function () {
        post(r.undo).then(function () { return openContact(CUR, true); }).then(load).catch(failed);
      }]]);
    });
  }
  function saveContact() {
    if (!Object.keys(draft).length) { mode = "view"; drawContact(); return Promise.resolve(true); }
    var id = CUR;
    /* Resolves true when saved, false when not: on failure the draft and the panel stay as they are. */
    return post("/m/api/contacts/" + id + "/edit", draft).then(function (r) { return applySaved(r).then(function () { return true; }); })
      .catch(function () { failed(); return false; });
  }
  /* Reminder: writes straight through, no Save (the Mac does the same). */
  function setReminder(value) {
    if (!detail || value === detail.follow_up) return;
    post("/m/api/contacts/" + CUR + "/edit", { follow_up: value }).then(function (r) {
      return applySaved(r, value ? "Reminder set." : "Reminder cleared.");
    }).catch(failed);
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
  function newOpp() {
    var c = detail;
    askModal("New opportunity with " + contactLabel(c),
      'A piece of work that might happen. It goes into Open on the Pipeline.<input id="mTyped" class="typed" autocomplete="off" ' +
      'maxlength="300" placeholder="Title" aria-label="Title" value="' + esc((c.company || contactLabel(c)) + ": ") + '">',
      [{ label: "Create", cls: "primary", fn: function (title) {
        fetch("/projects", { method: "POST", credentials: "same-origin",
          body: new URLSearchParams({ title: (title || "").trim(), contact_id: String(c.id), csrf_token: csrf }) })
          .then(function (r) { if (!r.ok) throw new Error("http"); window.location.href = r.url; }).catch(failed);
      } }, { label: "Cancel", safe: true }]);
    var input = $("mTyped");
    input.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); modalPick(0); } });
    input.focus();
  }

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
    if (o) { e.preventDefault(); openContact(parseInt(o.getAttribute("data-open"), 10)); return; }
    var a = t.closest("[data-act]");
    if (a) {
      var act = a.getAttribute("data-act");
      ({ "bulk-tag": bulkTag, "bulk-merge": bulkMerge, "bulk-hide": bulkHide, "bulk-restore": bulkRestore,
        "bulk-clear": clearPick, "hide-one": hideOne, "show-one": showOne, "new-opp": newOpp,
        "clear-reminder": function () { setReminder(""); } }[act] || function () {})();
      return;
    }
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
    if (mode === "edit" && Object.keys(draft).length) saveContact().then(function (ok) { if (ok !== false) openContact(id); }); else openContact(id);
  }
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.matches("[data-pick]")) { pick(parseInt(t.getAttribute("data-pick"), 10), t.checked); return; }
    if (t.matches("[data-pickall]")) { pickAll(t.checked); return; }
    if (t.id === "filter" || t.id === "ftag") { renderCrm(); return; }
    if (t.id === "f_follow_up" && mode !== "edit") { setReminder(t.value.trim()); return; }   // in edit it is just part of the draft
    if (t.matches("[data-field]")) onField(e);
  });
  document.addEventListener("input", function (e) {
    if (e.target.id === "q") renderCrm();
    else if (e.target.matches && e.target.matches("[data-field]")) onField(e);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      if ($("modal").classList.contains("on")) closeModal();
      else if ($("panel").classList.contains("on")) closeContact();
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
  load();
})();
