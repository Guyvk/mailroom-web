/* Pipeline view (carbon copy of the Mac page, slice 40): the board (Reminders, Open, Talking, Waiting on them,
   Active, Closed), drag to move, the opportunity panel (renderPipeline, pipeColumn, oppCard, remContactCard,
   remMailCard, oppView, oppEditor, oppDialog on the Mac). Differences: data comes from /m/api/pipeline
   (tenant-scoped JSON), every change writes through with an Undo toast, clicks and drags are delegated (CSP:
   no inline handlers), and what this app has no equivalent for (files, Write, discipline list, new contact
   from the dialog, Mail.app) is left out. A failed write never throws away what was typed: the field, the
   dialog or the panel stays as it was and the board is redrawn from the server. Every dynamic value goes
   through esc() before it is put into markup. */
(function () {
  "use strict";
  var csrf = document.body.getAttribute("data-csrf") || "";
  var D = null;                                   // board json
  var P = {};                                     // id -> project (live and archived)
  var C = {};                                     // id -> contact
  var CLOSING = null;                             // card whose outcome is being chosen on the board
  var DRAG = null;
  var OPP = null, detail = null, EDIT = false, PENDING = false;
  var CARD = null;                                // contact card shown in the panel, beside the board (id)
  var CEDIT = false, CDATA = null;                // that card is being edited here (the Mac edits it in the same panel)
  var FAILED = {};                                // panel fields whose save failed (kept, not lost)
  var modalActions = [];
  var SEED = null, PICK = {}, DUP = {}, DIALOG = false, ARCH = false;
  var SAVING = {};                                // panel fields with a save in flight: key -> promise
  var first = true;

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
  function fail(r) {
    return r.text().then(function (t) {
      var msg = "";
      try { var j = JSON.parse(t); if (typeof j.detail === "string" && [400, 409, 422, 429].indexOf(r.status) > -1) msg = j.detail; } catch (e) { /* not json */ }
      var err = new Error("http " + r.status); err.detail = msg; throw err;
    });
  }
  function post(url, data) {
    var body = new URLSearchParams(data || {});
    body.set("csrf_token", csrf);
    return fetch(url, { method: "POST", credentials: "same-origin", body: body, headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? ((r.headers.get("content-type") || "").indexOf("json") > -1 ? r.json() : {}) : fail(r); })
      .then(function (j) { if (window.mrRemindersRefresh) setTimeout(window.mrRemindersRefresh, 0); return j; });   // the Mac redraws its reminder cards after every change
  }
  function getJson(url) {
    return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : fail(r); });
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
  function failed(err, title) {
    toast("bad", title || "That did not work", (err && err.detail ? err.detail + " " : "") + "Nothing was changed. Try again.");
  }

  /* ---- modal (the Mac's askModal) ---- */
  function askModal(title, body, actions, opts) {
    modalActions = actions;
    DIALOG = false;
    $("modal").classList.toggle("roomy", !!(opts && opts.roomy));
    $("mTitle").textContent = title;
    $("mBody").innerHTML = body;
    $("mFoot").innerHTML = actions.map(function (a, i) {
      return '<button type="button" class="btn ' + (a.cls || "") + '" data-modal="' + i + '">' + esc(a.label) + "</button>";
    }).join("");
    $("mscrim").classList.add("on");
    $("modal").classList.add("on");
    var safe = actions.findIndex(function (a) { return a.safe; });
    var b = $("mFoot").children[safe > -1 ? safe : actions.length - 1];
    if (b) b.focus();
  }
  function closeModal() { DIALOG = false; $("mscrim").classList.remove("on"); $("modal").classList.remove("on"); modalActions = []; }
  function modalPick(i) {
    var action = modalActions[i];
    closeModal();
    if (action && action.fn) action.fn();
  }

  /* ---- plain helpers ---- */
  function contactLabel(c) { return c ? (c.name || c.company || c.email || "(unnamed contact)") : ""; }
  function todayIso() {            // the same zone as the dates shown (static/dates.js)
    if (window.MrDates) return MrDates.todayIso();
    var d = new Date();
    return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
  }
  function dueDate(text) { var m = /^(\d{4}-\d{2}-\d{2})/.exec(text || ""); return m ? m[1] : ""; }
  function isDue(date) { var d = dueDate(date); return !!d && d <= todayIso(); }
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
  function whenTag(date) {
    var d = dueDate(date);
    if (!d) return "";
    return '<span class="wtag' + (isDue(d) ? " due" : "") + '" title="' + esc(d) + '">' + esc(whenText(d)) + "</span>";
  }
  function fmtDay(v) { return window.MrDates ? MrDates.fmt(v, false) : String(v).slice(0, 10); }
  function linkifyNotes(text) {
    return esc(text).replace(/\b(?:https?:\/\/|www\.)[^\s<>"'()]+[^\s<>"'().,;:!?]/gi, function (u) {
      return '<a href="' + (/^www\./i.test(u) ? "https://" + u : u) + '" target="_blank" rel="noopener">' + u + "</a>";
    }).replace(/\n/g, "<br>");
  }
  function stageLabel(s) { var f = D.stages.filter(function (x) { return x[0] === s; })[0]; return f ? f[1] : ((D.names && D.names.stages[s]) || s); }
  function isFinal(s) { return (D.finals || [D.final]).indexOf(s) > -1; }
  function liveFirst() { return D.stages[0][0]; }
  function outcomeLabel(o) { var f = D.outcomes.filter(function (x) { return x[0] === o; })[0]; return f ? f[1] : ((D.names && D.names.outcomes[o]) || o); }
  /* A tag's colour is the one set in Settings; a tag nobody coloured keeps the hue the board always gave it (same
     hash, computed by the server when the tag was made), so the default board looks as it did. */
  function colorOf(tag) {
    var l = (D.tag_list || []).filter(function (t) { return t.name.toLowerCase() === tag; })[0];
    return l ? l.color : ((D.disc_colors || {})[tag] || "");        // a removed tag's word keeps its hashed colour (the Mac rule)
  }
  function discList() { return (D.tag_list || []).map(function (t) { return t.name; }); }

  /* ---- data ---- */
  function index() {
    P = {}; C = {};
    D.projects.concat(D.archived).forEach(function (p) { P[p.id] = p; });
    DUP = {};
    D.contacts.forEach(function (c) { C[c.id] = c; { var l = baseLabel(c); DUP[l] = (DUP[l] || 0) + 1; } });
  }
  var BOARD = "";                                 // chosen board id ("" = the first, or the card's own)
  function drawTabs() {
    var box = $("boardTabs");
    if (!box) return;
    if (D.boards.length < 2) { box.innerHTML = ""; box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = D.boards.map(function (b) {
      return '<button type="button" class="btn btab" data-board="' + b.id + '" aria-pressed="' + (b.id === D.board ? "true" : "false") + '">' + esc(b.name) +
        (b.count ? " <b>" + b.count + "</b>" : "") + "</button>";
    }).join("") + (D.demo ? "" : '<a class="btn" href="/settings?board=1" title="Rename stages, add boards">Edit boards</a>');
  }
  function load() {
    var qs0 = new URLSearchParams(window.location.search), url = "/m/api/pipeline";
    if (BOARD) url += "?board=" + encodeURIComponent(BOARD);
    else if (first && qs0.get("opp")) url += "?opp=" + encodeURIComponent(qs0.get("opp"));
    return getJson(url).then(function (d) {
      D = d; BOARD = String(d.board); index();
      drawTabs();
      fillTags();
      renderPipeline();
      if (first) {
        first = false;
        var q = new URLSearchParams(window.location.search);
        if (q.get("archived") === "1") setArch(true);
        if (window.history && history.replaceState && window.location.search) history.replaceState(null, "", "/m/pipeline");
        if (q.get("opp")) openOpp(parseInt(q.get("opp"), 10));
        else if (q.get("new")) oppDialog({ contact_id: parseInt(q.get("new"), 10) });
        else if (q.get("message")) fromDigest(parseInt(q.get("message"), 10));
      } else if (OPP && !EDIT) {
        return reloadDetail();
      }
    }).catch(function (err) {
      if (!D) $("board").innerHTML = '<div class="pempty">The board could not be loaded. Reload the page to try again.</div>';
      else failed(err);
    });
  }
  function reloadDetail() {
    if (!OPP) return Promise.resolve();
    return getJson("/m/api/projects/" + OPP).then(function (d) { detail = d; drawOpp(); }).catch(function () { /* panel keeps what it shows */ });
  }
  function refresh() { return load(); }

  /* The Mac filters by discipline; the web has no discipline list, so the same control filters by the contact's tags. */
  function fillTags() {
    var sel = $("pdisc"), keep = sel.value, seen = {}, names = [];
    (D.tag_list || []).forEach(function (t) { seen[t.name.toLowerCase()] = t.name; names.push(t.name.toLowerCase()); });     // your tags, in your order
    D.projects.concat(D.archived).forEach(function (o) { var k = (o.discipline || "").toLowerCase(); if (k && !seen[k]) { seen[k] = o.discipline; names.push(k); } });
    D.contacts.forEach(function (c) { (c.tags || []).forEach(function (t) { if (!seen[t.toLowerCase()]) { seen[t.toLowerCase()] = t; names.push(t.toLowerCase()); } }); });
    sel.innerHTML = '<option value="">Any discipline</option><option value="none">No discipline set</option>' +
      names.map(function (k) { return '<option value="' + esc(k) + '">' + esc(seen[k]) + "</option>"; }).join("");
    sel.value = keep;
    if (sel.value !== keep) sel.value = "";
  }
  function tagOf(contactId) { var c = C[contactId]; return c && c.tags && c.tags.length ? c.tags[0].toLowerCase() : ""; }
  /* The card's discipline is the opportunity's own word; an opportunity with none falls back to its contact's tags. */
  function discOf(o) { return o.discipline ? o.discipline.toLowerCase() : tagOf(o.contact_id); }
  function oppOk(o, dq) {
    if (!dq) return true;
    if (o.discipline) return dq === "none" ? false : o.discipline.toLowerCase() === dq;
    return tagOk(o.contact_id, dq);
  }
  function tagOk(contactId, dq) {
    if (!dq) return true;
    var c = C[contactId], tags = c ? (c.tags || []).map(function (t) { return t.toLowerCase(); }) : [];
    return dq === "none" ? !tags.length : tags.indexOf(dq) > -1;
  }

  /* ---- the board ---- */
  function oppMatches(o, q) {
    if (!q) return true;
    var c = C[o.contact_id] || {};
    return [o.title, o.next_step, o.notes, contactLabel(c), c.company, c.email].filter(Boolean).join(" ").toLowerCase().indexOf(q) > -1;
  }
  function pipeColumn(id, title, n, body) {
    var target = id !== "reminders";
    return '<div class="pcol" data-stage="' + esc(id) + '"' + (target ? ' data-drop="1"' : "") + "><h3>" + esc(title) + "<b>" + (n || "") + "</b></h3>" + body + "</div>";
  }
  function moveSelect(o) {
    return '<select class="moveto" data-moveto="' + o.id + '" aria-label="Move ' + esc(o.title) + ' to a stage"><option value="">Move to…</option>' +
      D.stages.filter(function (s) { return s[0] !== o.stage; }).map(function (s) {
        return '<option value="' + esc(s[0]) + '">' + esc(s[1]) + "</option>";
      }).join("") + "</select>";
  }
  function oppCard(o) {
    var c = C[o.contact_id], known = !!c, closed = isFinal(o.stage);
    var acts;
    if (CLOSING === o.id) {
      acts = '<span class="at">Closed as</span>' + D.outcomes.map(function (x) {
        return '<button type="button" class="btn" data-act="close-as" data-id="' + o.id + '" data-outcome="' + esc(x[0]) + '">' + esc(x[1]) + "</button>";
      }).join("") + '<button type="button" class="btn" data-act="close-cancel">Cancel</button>';
    } else if (closed) {
      acts = '<button type="button" class="btn" data-act="reopen" data-id="' + o.id + '" title="Back to Open">Reopen</button><span class="sp"></span>' + mailButton(o) + moveSelect(o);
    } else {
      acts = '<span class="sp"></span>' + mailButton(o) + moveSelect(o);
    }
    var org = o.org || (c && c.company) || "";
    var hue = discOf(o) ? colorOf(discOf(o)) : "";
    return '<div class="pcard' + (hue ? " disc" : "") + '" data-opp="' + o.id + '" draggable="true" tabindex="0"' + (hue ? ' data-hue="' + esc(hue) + '"' : "") +
      ' title="Open this beside the board">' +
      '<div class="ptop"><div class="ptitle">' + esc(o.title) + "</div></div>" +
      '<div class="pwho pwith"><span class="pname">' + (known
        ? '<a href="/m/crm?open=' + o.contact_id + '" data-contact="' + o.contact_id + '" title="Open the contact card">' + esc(contactLabel(c)) + "</a>"
        : '<span title="This contact is no longer in the CRM">(contact gone)</span>') + "</span>" + (closed ? "" : whenTag(o.due)) + "</div>" +
      (org ? '<div class="porg" title="' + esc(org) + '">' + esc(org) + "</div>" : "") +
      (o.next_step && !closed ? '<div class="pnext"><b>Next</b>' + esc(o.next_step) + "</div>" : "") +
      (closed ? '<span class="otag' + (o.outcome === "won" ? " won" : "") + '">' + esc(outcomeLabel(o.outcome)) + " · " + esc(fmtDay(o.closed)) + "</span>" : "") +
      '<div class="pact">' + acts + "</div></div>";
  }
  function mailButton(o) {
    return o.mail_id
      ? '<a class="btn" href="/messages/' + o.mail_id + '" title="Open the mail this is about">Open mail</a>'
      : '<button type="button" class="btn" disabled title="No mail on record">Open mail</button>';
  }
  function remContactCard(c) {
    var sent = ((D.reminders || {}).last_sent || {})[c.id];
    return '<div class="pcard rem" draggable="true" data-rem-contact="' + c.id + '">' +
      '<div class="pwho"><a href="/m/crm?open=' + c.id + '" data-contact="' + c.id + '" title="Open this contact">' + esc(contactLabel(c)) + "</a>" + whenTag(c.follow_up) + "</div>" +
      (c.follow_up && !dueDate(c.follow_up) ? '<div class="pnext">' + esc(c.follow_up) + "</div>" : "") +
      (c.company ? '<div class="pnext">' + esc(c.company) + "</div>" : "") +
      '<div class="pact"><button type="button" class="btn" data-act="promote-contact" data-id="' + c.id + '" title="Write down what this is about and the next step. The date moves onto the opportunity.">Make it an opportunity</button>' +
      '<span class="sp"></span>' + (sent ? '<a class="btn" href="/messages/' + sent.id + '" title="Open the last mail you sent them \u2014 ' + esc(fmtDay(sent.date)) + '">Open mail</a>'
        : '<button type="button" class="btn" disabled title="Nothing in the archive was ever sent to this address">Open mail</button>') + "</div></div>";
  }
  function remMailCard(r) {
    var c = r.contact_id ? C[r.contact_id] : null;
    return '<div class="pcard rem" draggable="true" data-rem-mail="' + r.message_id + '">' +
      '<div class="pwho">' + (c ? '<a href="/m/crm?open=' + c.id + '" data-contact="' + c.id + '" title="Open this contact">' + esc(contactLabel(c)) + "</a>"
        : '<span title="' + esc(r.addr) + '">' + esc(r.sender || "(unknown sender)") + "</span>") + whenTag(r.date) + "</div>" +
      '<div class="ptitle" title="' + esc(r.subject) + '">' + esc(r.subject || "(no subject)") + "</div>" +
      '<div class="pnext">Put off until ' + esc(fmtDay(r.date)) + "</div>" +
      '<div class="pact"><button type="button" class="btn" data-act="promote-mail" data-id="' + r.message_id + '" title="Write down what this is about and the next step">Make it an opportunity</button>' +
      '<span class="sp"></span><a class="btn" href="/messages/' + r.message_id + '" title="Open this message">Open mail</a></div></div>';
  }

  function renderPipeline() {
    var box = $("board");
    if (!D || !box) return;
    if (ARCH) { renderArchived(box); return; }
    var q = $("pq").value.trim().toLowerCase(), dq = $("pdisc").value;
    var remC = D.reminders.contacts.map(function (id) { return C[id]; }).filter(function (c) {
      return c && (!q || [contactLabel(c), c.company, c.email].filter(Boolean).join(" ").toLowerCase().indexOf(q) > -1) && tagOk(c.id, dq);
    }).sort(function (a, b) { return (dueDate(a.follow_up) || "9999").localeCompare(dueDate(b.follow_up) || "9999") || a.id - b.id; });   // same date: the order they were added, like the Mac
    var remM = D.reminders.mails.filter(function (r) {
      return (!q || [r.subject, r.sender].filter(Boolean).join(" ").toLowerCase().indexOf(q) > -1) && (!dq || tagOk(r.contact_id, dq));
    });
    var cards = remC.map(remContactCard).concat(remM.map(remMailCard));
    var cols = [pipeColumn("reminders", "Reminders", cards.length, cards.join("") || '<div class="pempty">' + (q ? "Nothing matches." :
      "Nothing waiting. A date on a contact, or a message put off with <b>Remind me</b>, starts here.") + "</div>")];
    D.stages.forEach(function (s) {
      var key = s[0];
      var list = D.projects.filter(function (o) { return o.stage === key && oppMatches(o, q) && oppOk(o, dq); });
      if (isFinal(key)) list.sort(function (a, b) { return String(b.closed_at || "").localeCompare(String(a.closed_at || "")); });
      cols.push(pipeColumn(key, s[1], list.length, list.map(oppCard).join("") || '<div class="pempty">' + (q || dq ? "Nothing matches."
        : key === liveFirst() ? "Nothing here yet. Press <b>+ New opportunity</b> above, <b>+ Opp</b> on a message, or " + (TOUCH ? "press Make it an opportunity on a reminder" : "drag a reminder in") + "."
        : isFinal(key) ? "Nothing closed yet." : (TOUCH ? "Use Move to\u2026 on a card." : "Drag a card here.")) + "</div>"));
    });
    box.innerHTML = cols.join("");
    box.style.gridTemplateColumns = "repeat(" + cols.length + ",272px)";
    Array.prototype.forEach.call(box.querySelectorAll(".pcard[data-hue]"), function (card) {
      card.style.setProperty("border-top-color", card.getAttribute("data-hue"));
    });
    var live = D.projects.filter(function (o) { return !isFinal(o.stage); }).length, closed = D.projects.length - live;
    $("pipeSub").textContent = cards.length + " " + (cards.length === 1 ? "reminder" : "reminders") + ", " + live + " " +
      (live === 1 ? "opportunity"/*w*/ : "opportunities"/*w*/) + " live, " + closed + " closed. A card opens beside the board; that is where it is edited. " + (TOUCH ? "Use Move to\u2026 on a card to move it." : "Drag to move, sideways or up and down.");
  }

  /* Touch screens cannot drag: there the hints name the Move to... box on every card (simple start b11). */
  var TOUCH = false;
  try { TOUCH = !!(window.matchMedia && window.matchMedia("(pointer: coarse)").matches); } catch (e) { TOUCH = false; }

  /* The way back for archived opportunities, including ones whose contact is gone: a list, newest change first. */
  function renderArchived(box) {
    var q = $("pq").value.trim().toLowerCase(), dq = $("pdisc").value;
    var list = D.archived.filter(function (o) { return oppMatches(o, q) && oppOk(o, dq); });
    box.innerHTML = pipeColumn("archived", "Archived", list.length, list.map(function (o) {
      var c = C[o.contact_id];
      return '<div class="pcard" data-opp="' + o.id + '" tabindex="0" title="Open this beside the board">' +
        '<div class="ptop"><div class="ptitle">' + esc(o.title || "(unnamed)") + "</div></div>" +
        '<div class="pwho pwith"><span class="pname">' + (c ? esc(contactLabel(c)) : "(contact gone)") + "</span></div>" +
        '<div class="pnext"><b>Got to</b>' + esc(stageLabel(o.stage) + (isFinal(o.stage) && o.outcome ? " · " + outcomeLabel(o.outcome) : "")) + "</div></div>";
    }).join("") || '<div class="pempty">' + (q || dq ? "Nothing matches." : "Nothing archived.") + "</div>").replace(' data-drop="1"', "");
    $("pipeSub").textContent = D.archived.length + " archived. Open one to put it back on the board.";
  }
  function setArch(on) {
    ARCH = on;
    var b = $("pArch");
    if (b) { b.setAttribute("aria-pressed", on ? "true" : "false"); b.textContent = on ? "Back to the board" : "Archived"; }
    renderPipeline();
  }

  /* ---- moves (drag, Move to..., Reopen, Closed as) ---- */
  function moved(r, o, text) {
    toast("ok", "Moved", o.title + "\n" + text, [["Undo", function () {
      post(r.undo).then(refresh).then(function () { if (OPP) return reloadDetail(); }).catch(function (e) { failed(e); refresh(); });
    }]]);
  }
  function moveOpp(id, stage, outcome, before) {
    var o = P[id];
    if (!o) return;
    var data = { stage: stage };
    if (outcome) data.outcome = outcome;
    if (before) data.before_id = String(before);
    return post("/m/api/projects/" + id + "/move", data).then(function (r) {
      var done = r.project || {};
      moved(r, o, "In " + stageLabel(done.stage || stage) + (done.outcome ? " · " + outcomeLabel(done.outcome) : "") + ".");
      if (OPP === id) { detail = r.project; PENDING = false; drawOpp(); }
      return refresh();
    }).catch(function (err) { failed(err, "Not moved"); return refresh(); });     // redraw from what the server holds
  }
  function askClosing(id) { CLOSING = id; renderPipeline(); }

  /* ---- drag and drop: what is dragged is an id and a kind, nothing else ---- */
  function clearOver() {
    Array.prototype.forEach.call(document.querySelectorAll(".pcol.over,.pcard.before"), function (n) { n.classList.remove("over", "before"); });
  }
  document.addEventListener("dragstart", function (e) {
    var card = e.target.closest && e.target.closest(".pcard[draggable]");
    if (!card) return;
    if (card.hasAttribute("data-opp")) DRAG = { kind: "opp", id: parseInt(card.getAttribute("data-opp"), 10) };
    else if (card.hasAttribute("data-rem-contact")) DRAG = { kind: "contact", id: parseInt(card.getAttribute("data-rem-contact"), 10) };
    else if (card.hasAttribute("data-rem-mail")) DRAG = { kind: "mail", id: parseInt(card.getAttribute("data-rem-mail"), 10) };
    else return;
    e.dataTransfer.effectAllowed = "move";
    try { e.dataTransfer.setData("text/plain", DRAG.kind + ":" + DRAG.id); } catch (x) { /* some browsers refuse */ }
    card.classList.add("dragging");
  });
  document.addEventListener("dragend", function (e) {
    var card = e.target.closest && e.target.closest(".pcard");
    if (card) card.classList.remove("dragging");
    clearOver();
    DRAG = null;
  });
  document.addEventListener("dragover", function (e) {
    if (!DRAG) return;
    var col = e.target.closest && e.target.closest(".pcol[data-drop]");
    if (!col) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    clearOver();
    col.classList.add("over");
    var card = DRAG.kind === "opp" && e.target.closest(".pcard[data-opp]");
    if (card) card.classList.add("before");
  });
  document.addEventListener("dragleave", function (e) {
    var col = e.target.closest && e.target.closest(".pcol[data-drop]");
    if (col && !col.contains(e.relatedTarget)) col.classList.remove("over");
  });
  document.addEventListener("drop", function (e) {
    var col = e.target.closest && e.target.closest(".pcol[data-drop]");
    if (!col || !DRAG) return;
    e.preventDefault();
    var d = DRAG, stage = col.getAttribute("data-stage");
    var card = e.target.closest(".pcard[data-opp]");
    var beforeId = card ? parseInt(card.getAttribute("data-opp"), 10) : 0;
    clearOver();
    DRAG = null;
    if (d.kind === "opp") {
      var o = P[d.id];
      if (!o || d.id === beforeId) return;
      if (isFinal(stage) && !isFinal(o.stage)) { askClosing(d.id); return; }   // into Closed is a question, not a position
      moveOpp(d.id, stage, isFinal(o.stage) && isFinal(stage) ? o.outcome : "", beforeId);
    } else if (d.kind === "contact") promoteContact(d.id, stage);
    else promoteMail(d.id, stage);
  });

  /* ---- the new-opportunity dialog (the Mac's oppDialog) ---- */
  function baseLabel(c) {
    var bits = [contactLabel(c)];
    if (c.company && c.company !== contactLabel(c)) bits.push(c.company); else if (c.email) bits.push(c.email);
    return bits.join(" — ");
  }
  function pickLabel(c) { var l = baseLabel(c); return DUP[l] > 1 ? l + " (#" + c.id + ")" : l; }
  /* PICK is keyed by contact id; two contacts that read the same get "(#id)" so each label names one person. */
  function pickLabels() {
    PICK = {};
    var keep = SEED && SEED.contact_id;            // a contact removed from the CRM still names its own opportunity
    return D.contacts.filter(function (c) { return !c.hidden || c.id === keep; }).map(function (c) { PICK[c.id] = pickLabel(c); return PICK[c.id]; })
      .sort(function (a, b) { return a.localeCompare(b); });
  }
  function pickId(text) {
    var hit = Object.keys(PICK).filter(function (id) { return PICK[id] === text; });
    return hit.length === 1 ? parseInt(hit[0], 10) : 0;
  }
  function dialogState(o, who) {
    return JSON.stringify([o.title || "", o.org || "", o.next_step || "", o.due || "", o.notes || "", who || "", o.discipline || "", o.newContact ? 1 : 0, o.nc_name || "", o.nc_email || "", o.nc_org || ""]);
  }
  function field(id, label, value, placeholder) {
    return '<div class="cf"><label for="' + id + '">' + esc(label) + '</label><input id="' + id + '" class="mlink" type="text" autocomplete="off" spellcheck="false" value="' +
      esc(value || "") + '" placeholder="' + esc(placeholder || "") + '"></div>';
  }
  function discSelect(id, value, contact) {
    var names = discList(), cur = value || "";
    if (!cur && contact && !value) { var f = (contact.tags || []).filter(function (t) { return names.indexOf(t) > -1; })[0]; cur = f || ""; }
    var opts = names.slice();
    if (cur && opts.map(function (n) { return n.toLowerCase(); }).indexOf(cur.toLowerCase()) < 0) opts.push(cur);
    return '<div class="cf"><label for="' + id + '">Discipline</label><select id="' + id + '" class="mlink" data-dtouch><option value="">None</option>' +
      opts.map(function (n) { return '<option value="' + esc(n) + '"' + (n.toLowerCase() === cur.toLowerCase() ? " selected" : "") + ">" + esc(n) + "</option>"; }).join("") + "</select></div>";
  }
  function oppDialog(seed) {
    SEED = Object.assign({ discipline: "", contact_id: 0, title: "", next_step: "", due: "", notes: "", message_id: "", stage: "", org: "", who: "", clearFollowUp: false, fromContact: 0, newContact: false, nc_name: "", nc_email: "", nc_org: "" }, seed || {});
    if (isFinal(SEED.stage) || D.stages.every(function (s) { return s[0] !== SEED.stage; })) SEED.stage = liveFirst();
    var opts = pickLabels(), sc = SEED.contact_id ? C[SEED.contact_id] : null;
    var who = sc ? pickLabel(sc) : (SEED.who || "");
    if (!SEED.discipline && sc) { var dn = discList(), df = (sc.tags || []).filter(function (t) { return dn.indexOf(t) > -1; })[0]; SEED.discipline = df || ""; }   // what the server would pick too
    if (!SEED.base) SEED.base = dialogState(SEED, who);        // what the dialog opened with, to tell a typed draft from an untouched one
    askModal("New opportunity",
      field("opp_title", "Title", SEED.title, "What it is, in one line") +
      (SEED.newContact
        ? '<div class="fsec">Add a new contact</div>' + field("opp_ncname", "Name", SEED.nc_name, "Their name") +
          field("opp_ncemail", "Email", SEED.nc_email, "name@example.com") + field("opp_nccompany", "Company", SEED.nc_org, "Where they work") +
          '<div class="cd">' + (SEED.fresh ? "Not in the CRM yet. Add puts them in the CRM and makes the opportunity, in one step." : "Goes into the CRM as a hand-added contact.") + ' <a href="#" data-ncoff>Pick someone already in the CRM instead.</a></div>'
        : '<div class="cf"><label for="opp_who">With</label><input id="opp_who" class="mlink" type="text" autocomplete="off" spellcheck="false" list="oppContacts" value="' + esc(who) +
          '" placeholder="Start typing a contact\'s name"><datalist id="oppContacts">' + opts.map(function (l) { return '<option value="' + esc(l) + '"></option>'; }).join("") +
          '</datalist><div class="cd">Someone in the CRM, a person you have written to and heard back from. <a href="#" data-ncon>Add a new contact</a></div></div>') +
      discSelect("opp_disc", SEED.discipline, sc) +
      field("opp_org", "Organisation", SEED.org, sc && sc.company ? sc.company : "Empty means the contact's company") +
      field("opp_next", "Next step", SEED.next_step, "The one thing to do next") +
      '<div class="cf"><label for="opp_due">When</label><input id="opp_due" class="mlink" type="date" value="' + esc(SEED.due) + '">' +
      (SEED.clearFollowUp ? '<div class="cd">The reminder date on the contact moves onto this.</div>' : '<div class="cd">Optional. A due date shows up on the left as a reminder.</div>') + "</div>" +
      '<div class="cf"><label for="opp_notes">Notes</label><textarea id="opp_notes" class="mlink calnotes" spellcheck="false">' + esc(SEED.notes) + "</textarea></div>" +
      '<p class="hint dlghint">Goes into <b>' + esc(stageLabel(SEED.stage)) + "</b>" +
      (SEED.message_id ? ", with <b>Open mail</b> pointing at the message it came from" : "") + ".</p>",
      [{ label: "Cancel", safe: true }, { label: "Add", cls: "primary", fn: addOppFromDialog }], { roomy: true });
    DIALOG = true;
    var f = $(SEED.newContact ? "opp_title" : (who ? "opp_title" : "opp_who"));
    if (f) f.focus();
  }
  function readDialog() {
    var v = function (id) { var e = $(id); return e ? e.value : ""; };
    var who = SEED.newContact ? "" : v("opp_who").trim();
    var nc = SEED.newContact ? { nc_name: v("opp_ncname").trim(), nc_email: v("opp_ncemail").trim(), nc_org: v("opp_nccompany").trim() } : {};
    return Object.assign({}, SEED, nc, { title: v("opp_title").trim(), org: v("opp_org").trim(), next_step: v("opp_next").trim(), due: v("opp_due"),
      notes: v("opp_notes"), who: who, contact_id: SEED.newContact ? 0 : pickId(who), discipline: v("opp_disc"), discTouched: SEED.discTouched || false });
  }
  /* Scrim click or Escape on the new-opportunity dialog: a typed draft is never dropped without asking. */
  function dismissModal() {
    if (!DIALOG && modalActions.length) {                 // a confirm is open: Escape or the scrim means its safe choice
      var safe = modalActions.findIndex(function (a) { return a.safe; });
      if (safe > -1) { modalPick(safe); return; }
    }
    if (DIALOG && $("opp_title")) {
      var d = readDialog();
      if (dialogState(d, d.who) !== d.base) {
        askModal("Discard this draft?", "What you typed in the new opportunity is not saved yet.",
          [{ label: "Keep editing", safe: true, fn: function () { oppDialog(d); } }, { label: "Discard", cls: "danger" }]);
        return;
      }
    }
    closeModal();
  }
  function addOppFromDialog() {
    var seed = readDialog();
    var complain = function (title, text, focus) {
      toast("bad", title, text);
      oppDialog(seed);                                    // the dialog comes back with everything typed still in it
      var e = $(focus); if (e) e.focus();
    };
    if (!seed.title) return complain("Say what it is", "An opportunity needs a title before it goes on the board.", "opp_title");
    if (seed.newContact) {
      if (!seed.nc_name && !seed.nc_email) return complain("Who is it with?", "A new contact needs a name or an address \u2014 one is enough.", "opp_ncname");
      var made = { name: seed.nc_name, email: seed.nc_email, org_name: seed.nc_org };
      return post("/m/api/contacts/new", made).then(function (c) {
        return refresh().then(function () { return c; });
      }, function (err) {
        toast("bad", "Contact not added", (err.detail ? err.detail + " " : "") + "Nothing was saved. Your text is still in the dialog.");
        oppDialog(seed);
        return null;
      }).then(function (c) {
        if (!c) return;
        var label = seed.nc_name || seed.nc_email || seed.nc_org;
        seed.newContact = false; seed.contact_id = c.id; seed.who = ""; seed.addedName = label; seed.addedUndo = c.undo;
        saveOpp(seed);
      });
    }
    if (!seed.contact_id) return complain("Who is it with?", seed.who ? seed.who + "\nis not a contact in the CRM. Pick one from the list, or add them." : "Pick a contact from the list, or add a new one.", "opp_who");
    saveOpp(seed);
  }
  function saveOpp(seed) {
    var data = { title: seed.title, contact_id: String(seed.contact_id), org_name: seed.org, next_step: seed.next_step, due: seed.due, notes: seed.notes, stage: seed.stage || liveFirst(), board_id: String(D.board) };
    if (seed.discTouched) { data.discipline = seed.discipline || ""; data.set_discipline = "1"; }      // untouched: the server picks the contact's tag
    if (seed.message_id) data.message_id = String(seed.message_id);
    post("/m/api/projects", data).then(function (r) {
      var p = r.project, undo = [r.undo];
      // The date moves off the contact it came from, and only while the opportunity is still with that contact.
      var clear = seed.clearFollowUp && seed.fromContact && seed.fromContact === seed.contact_id
        ? post("/m/api/contacts/" + seed.fromContact + "/edit", { follow_up: "" }).then(function (e) { undo.push(e.undo); }).catch(function () { /* the opportunity stands; the date stays on the contact */ })
        : Promise.resolve();
      return clear.then(refresh).then(function () {
        toast("ok", "On the board", p.title + "\nIn " + stageLabel(p.stage) + "." + (seed.addedName ? "\n" + seed.addedName + " was added to the CRM." : ""), [["Undo", function () {
          post(undo[0]).then(function (gone) {
            if (OPP === p.id) closeOpp(true);
            if (!undo[1]) return refresh();
            return post(undo[1]).then(refresh).catch(function () {
              // the opportunity is gone but the date is not back: say exactly that, and offer to bring it back
              refresh();
              toast("bad", "Only half undone", p.title + "\nThe opportunity was removed, but the reminder date could not be put back on the contact.",
                [["Bring the opportunity back", function () { post(gone.undo).then(refresh).catch(function () { failed(); refresh(); }); }]], 15000);
            });
          }).catch(function (e) { toast("bad", "Not undone", "Try again from the board."); refresh(); });
        }]]);
      });
    }).catch(function (err) {
      if (seed.addedName) {                              // the contact is in; say so, and let it be taken back
        toast("bad", "Contact added", seed.addedName + " is in the CRM; the opportunity was not saved.",
          [["Undo", function () { post(seed.addedUndo).then(refresh).catch(function () { toast("bad", "Not undone", "The contact stays in the CRM."); }); }]]);
      } else toast("bad", "Not saved", (err.detail ? err.detail + " " : "") + "The opportunity was not added. Your text is still in the dialog.");
      oppDialog(seed);                                    // keep the draft
    });
  }
  /* The digest's "+ Opp": the dialog opens with the subject as the title and the message linked (the Mac's trackOpp). */
  function fromDigest(mid) {
    getJson("/m/api/messages/" + mid + "/opp-seed").then(function (s) {
      if (s.opp_id) return openOpp(s.opp_id);
      /* Not in the CRM yet: one step. The dialog opens with their name and address filled in; Add puts them in the
         CRM and makes the opportunity together (nothing is saved before Add). */
      if (!s.contact_id) { oppDialog({ newContact: true, nc_name: s.name || "", nc_email: s.email || "", title: s.title, message_id: mid, stage: "open", fresh: true }); return; }
      oppDialog({ contact_id: s.contact_id, title: s.title, message_id: mid, stage: "open" });
    }).catch(function () { toast("bad", "Not found", "That message is not in your mail."); });
  }
  function promoteContact(id, stage) {
    var c = C[id];
    if (!c) return;
    oppDialog({ contact_id: id, due: dueDate(c.follow_up), notes: c.follow_up && !dueDate(c.follow_up) ? c.follow_up : "", clearFollowUp: !!c.follow_up, fromContact: id, stage: stage || "open" });
  }
  function promoteMail(mid, stage) {
    var r = D.reminders.mails.filter(function (x) { return x.message_id === mid; })[0];
    if (!r) return;
    if (!r.contact_id) { fromDigest(mid); return; }                 // not in the CRM yet: Add them and make the opportunity
    oppDialog({ contact_id: r.contact_id, title: r.subject, due: r.date, message_id: mid, stage: stage || "open" });
  }

  /* ---- the opportunity panel ---- */
  function openDrawer() { $("panel").classList.add("on"); document.body.classList.add("docked"); }
  function closeDrawer() { $("panel").classList.remove("on"); document.body.classList.remove("docked"); }
  function openOpp(id) {
    return getJson("/m/api/projects/" + id).then(function (d) {
      if (d.board_id && String(d.board_id) !== BOARD) { BOARD = String(d.board_id); return load().then(function () { return d; }); }
      return d;
    }).then(function (d) {
      OPP = id; CARD = null; CEDIT = false; detail = d; EDIT = false; PENDING = false; FAILED = {};
      drawOpp();
      openDrawer();
    }).catch(function (err) { toast("bad", "Not found", "That opportunity is not on your board."); });
  }
  function closeOpp(force) {
    var go = function () { OPP = null; CARD = null; CEDIT = false; detail = null; EDIT = false; PENDING = false; FAILED = {}; SAVING = {}; closeDrawer(); };
    if (force) { go(); return Promise.resolve(); }
    if (CARD && CEDIT) return saveCard(true).then(function (ok) { if (ok) go(); });   // closing saves, like the Mac
    flushActive();
    return settle().then(function () {              // a save still in flight is waited for before anything is closed
      if (Object.keys(FAILED).length) {
        askModal("Close without saving?", "Some changes in this panel did not save. They are still in the fields. Close now and they are lost.",
          [{ label: "Keep editing", safe: true }, { label: "Close anyway", cls: "danger", fn: go }]);
        return;
      }
      go();
    });
  }
  function flushActive() {
    var a = document.activeElement;
    if (OPP && detail && EDIT && a && a.matches && a.matches("[data-ofield]")) saveField(a);
  }
  function settle() {
    return Promise.all(Object.keys(SAVING).map(function (k) { return SAVING[k]; })).then(function () {
      return Object.keys(SAVING).length ? settle() : null;
    });
  }
  /* The contact card beside the board (read here; "Edit in the CRM" opens the full card for changes). */
  function openContactCard(cid) {
    return getJson("/m/api/contacts/" + cid).then(function (c) {
      flushActive();
      return settle().then(function () {
        CARD = c.id; EDIT = false; PENDING = false; CEDIT = false; CDATA = c;
        drawCard(c);
        openDrawer();
      });
    }).catch(function () { toast("bad", "Not found", "That contact is not in your CRM."); });
  }
  /* The contact card beside the board is editable in place (the Mac edits it in the same panel). The common fields
     are here; addresses, tags and custom fields stay in the CRM ("More in the CRM"). Only what you touched is sent. */
  var CFIELDS = [["name", "Name", 320], ["job_title", "Job title", 200], ["org_name", "Company", 320], ["location", "Location", 200],
    ["phone", "Phone", 100], ["follow_up", "Reminder", 2000]];
  function cstored(c, k) { return k === "org_name" ? c.company : (c[k] || ""); }
  function cardEditor(c) {
    var h = '<div class="fsec">Contact</div><div class="opp" id="card-' + c.id + '">';
    CFIELDS.forEach(function (f) {
      h += '<label class="ol">' + f[1] + '</label><input data-cfield="' + f[0] + '" maxlength="' + f[2] + '" value="' + esc(cstored(c, f[0])) + '" autocomplete="off">';
    });
    h += '<label class="ol">Links</label><textarea data-cfield="links" rows="2">' + esc((c.links || []).join("\n")) + "</textarea>";
    h += '<label class="ol">Notes</label><textarea data-cfield="notes" maxlength="10000">' + esc(c.notes || "") + "</textarea>";
    h += '<div class="oact"><button type="button" class="btn primary" data-act="card-save">Save</button><button type="button" class="btn" data-act="card-cancel">Cancel</button>' +
      '<span class="sp"></span><a class="btn" href="/m/crm?open=' + c.id + '" title="Addresses, tags and more fields are changed in the CRM">More in the CRM</a></div></div>';
    return h;
  }
  function cardChanges() {
    var out = {};
    Array.prototype.forEach.call(document.querySelectorAll("#dBody [data-cfield]"), function (f) {
      var k = f.getAttribute("data-cfield"), was = k === "links" ? (CDATA.links || []).join("\n") : cstored(CDATA, k);
      if (f.value.replace(/\r\n/g, "\n").trim() !== String(was || "").trim()) out[k] = f.value;
    });
    return out;
  }
  function saveCard(quiet) {
    var changes = cardChanges(), id = CARD;
    if (!Object.keys(changes).length) { CEDIT = false; if (!quiet) drawCard(CDATA); return Promise.resolve(true); }
    return post("/m/api/contacts/" + id + "/edit", changes).then(function (r) {
      CEDIT = false; CDATA = r.contact;
      toast("ok", "Saved", contactLabel(r.contact) + " saved.", [["Undo", function () {
        post(r.undo).then(function () { return refresh(); }).then(function () { if (CARD === id) return openContactCard(id); }).catch(function (e) { failed(e); });
      }]]);
      if (CARD === id) drawCard(r.contact);
      return refresh().then(function () { return true; });
    }).catch(function (err) {
      toast("bad", "Not saved", (err.detail ? err.detail + " " : "") + "Your text is still in the boxes. Try again.");
      return false;                                   // the panel and what was typed stay
    });
  }
  function drawCard(c) {
    if (CEDIT) {
      $("dTitle").textContent = contactLabel(c);
      $("dBody").innerHTML = cardEditor(c);
      $("dEdit").hidden = true; $("dFoot").hidden = true;
      return;
    }
    var rows = [];
    if (c.company) rows.push(row("Organisation", esc(c.company)));
    if (c.job_title) rows.push(row("Title", esc(c.job_title)));
    if (c.emails && c.emails.length) rows.push(row("Email", c.emails.map(function (e) { return "<div>" + esc(e) + "</div>"; }).join(""), "multi"));
    if (c.phone) rows.push(row("Phone", esc(c.phone)));
    if (c.location) rows.push(row("Location", esc(c.location)));
    if (c.links && c.links.length) rows.push(row("Links", linkifyNotes(c.links.join("\n")), "multi"));
    if (c.tags && c.tags.length) rows.push(row("Tags", c.tags.map(function (t) { return '<span class="vtag">' + esc(t) + "</span>"; }).join("")));
    if (c.follow_up) rows.push(row("Reminder", esc(dueDate(c.follow_up) ? fmtDay(c.follow_up) + " " : "") + (dueDate(c.follow_up) ? whenTag(c.follow_up) : esc(c.follow_up))));
    if (c.notes) rows.push(row("Notes", linkifyNotes(c.notes), "multi"));
    var opps = (c.projects || []).map(function (p) {
      return '<a class="oppline" href="#" data-openopp="' + p.id + '" title="Open this opportunity"><span class="olt">' + esc(p.title) +
        '</span><span class="old">' + esc(p.stage_name || stageLabel(p.stage)) + "</span></a>";
    }).join("");
    var msgs = (c.waiting || []).concat(c.recent || []).slice(0, 8).map(function (m) {
      return '<a class="oppline" href="/messages/' + m.id + '" title="Open this message"><span class="olt">' + esc(m.subject || "(no subject)") + "</span></a>";
    }).join("");
    $("dTitle").textContent = contactLabel(c);
    var back = $("dBack");
    if (OPP && detail) { back.textContent = "‹ " + (detail.title || "Opportunity"); back.hidden = false; back.setAttribute("data-back", "opp"); }
    else back.hidden = true;
    $("dBody").innerHTML = '<div class="fsec">Contact</div><div class="opp" id="card-' + c.id + '"><dl class="vdl">' + rows.join("") + "</dl>" +
      (rows.length ? "" : '<div class="vempty">Nothing written on this contact yet.</div>') +
      (opps ? '<div class="fsec">Opportunities</div>' + opps : "") +
      (msgs ? '<div class="fsec">Conversations</div>' + msgs : "") +
      '<div class="oact"><button type="button" class="btn" data-act="card-edit" title="Change this contact here">Edit</button><span class="sp"></span><a class="btn" href="/m/crm?open=' + c.id + '" title="Addresses, tags and more fields are changed in the CRM">More in the CRM</a></div></div>';
    $("dEdit").hidden = true; $("dFoot").hidden = true;
  }
  function backToOpp() { CARD = null; CEDIT = false; $("dBack").removeAttribute("data-back"); drawOpp(); }
  function row(label, value, cls) { return '<div class="vrow' + (cls ? " " + cls : "") + '"><dt>' + label + "</dt><dd>" + value + "</dd></div>"; }
  function convLines(o) {
    return (o.conversations || []).map(function (m) {
      return '<a class="oppline" href="/messages/' + m.id + '" title="Open this message"><span class="olt">' + esc(m.subject || "(no subject)") +
        '</span><span class="olm">' + esc(fmtDay(m.date)) + (m.count > 1 ? " · " + m.count + " messages" : "") + '</span><span class="olo">Open</span></a>';
    }).join("");
  }
  function mailLink(o) {
    return o.mail_id ? '<a class="btn" href="/messages/' + o.mail_id + '" title="Open the mail this is about">Open mail</a>'
      : '<span class="btn" aria-disabled="true" title="No mail on record for this">Open mail</span>';
  }
  function oppView(o, c) {
    var closed = isFinal(o.stage), rows = [];
    rows.push(row("With", c ? '<a href="/m/crm?open=' + c.id + '" data-contact="' + c.id + '" title="The contact card, beside the board">' + esc(contactLabel(c)) + "</a>" : "(contact gone)"));
    var org = o.org || (c && c.company) || "";
    if (org) rows.push(row("Organisation", esc(org)));
    var tags = ['<span class="vtag">' + esc(stageLabel(o.stage)) + "</span>"];
    if (closed && o.outcome) tags.push('<span class="vtag' + (o.outcome === "won" ? " on" : "") + '">' + esc(outcomeLabel(o.outcome)) + "</span>");
    if (o.discipline) tags.push('<span class="vtag">' + esc(o.discipline) + "</span>");
    else if (c && c.tags && c.tags.length) tags.push('<span class="vtag">' + esc(c.tags[0]) + "</span>");
    rows.push(row("Where it is", tags.join("")));
    if (o.next_step) rows.push(row("Next step", esc(o.next_step)));
    if (o.due) rows.push(row("When", esc(fmtDay(o.due)) + " " + (closed ? "" : whenTag(o.due))));
    if (o.notes) rows.push(row("Notes", linkifyNotes(o.notes), "multi"));
    return '<div class="opp" id="opp-' + o.id + '"><dl class="vdl">' + rows.join("") + "</dl>" +
      (!o.next_step && !o.notes ? '<div class="vempty">No next step or notes yet. Press Edit to fill them in.</div>' : "") +
      (o.conversations && o.conversations.length ? '<div class="fsec">Conversations</div>' + convLines(o) : "") +
      '<div class="oact"><span class="at">' + (closed ? "Closed " + esc(fmtDay(o.closed)) + (o.outcome ? " · " + esc(outcomeLabel(o.outcome)) : "") : "Since " + esc(fmtDay(o.created))) +
      '</span><span class="sp"></span>' + mailLink(o) + "</div>" +
      '<button type="button" class="oppdel" data-act="archive" title="Take it off the board. It stays on the contact card under Archived, with its notes.">Archive opportunity</button>' + '<button type="button" class="oppdel" data-act="delete" title="Delete this one opportunity. Undo stays on screen for a while.">Delete opportunity</button></div>';
  }
  function inp(key, value, attrs) {
    return '<input data-ofield="' + key + '" value="' + esc(value) + '" ' + (attrs || "") + (FAILED[key] ? ' class="bad"' : "") + ">";
  }
  function oppEditor(o, c) {
    var closed = isFinal(o.stage), stageNow = PENDING ? D.final : o.stage;
    var h = '<div class="opp' + (!closed && isDue(o.due) ? " due" : "") + '" id="opp-' + o.id + '">';
    h += '<label class="ol">Title</label>' + inp("title", o.title, 'maxlength="300"');
    h += '<label class="ol">With</label><div class="oppwho"><input data-owho value="' + esc(contactLabel(c)) + '" autocomplete="off" spellcheck="false" data-name="' + esc(contactLabel(c)) +
      '" list="oppContacts-' + o.id + '" title="Who this is with. Start typing another name to move it to them."><datalist id="oppContacts-' + o.id + '"></datalist>' +
      (c ? '<a class="btn" href="/m/crm?open=' + c.id + '" data-contact="' + c.id + '" title="The contact card, beside the board">Contact</a>' : "") + "</div>";
    h += '<div class="orow"><div><label class="ol">Organisation</label>' + inp("org_name", o.org, 'maxlength="320" placeholder="' + esc(c && c.company ? c.company : "None on the contact") +
      '" title="Empty means the contact\'s company. Set it here and it stays with this opportunity."') + "</div></div>";
    h += '<label class="ol">Discipline</label><select data-odisc>' + (function () {
      var names = discList(), cur = o.discipline || "", opts = names.slice();
      if (cur && opts.map(function (n) { return n.toLowerCase(); }).indexOf(cur.toLowerCase()) < 0) opts.push(cur);
      return '<option value="">None</option>' + opts.map(function (n) { return '<option value="' + esc(n) + '"' + (n.toLowerCase() === cur.toLowerCase() ? " selected" : "") + ">" + esc(n) + "</option>"; }).join("");
    })() + "</select>";
    h += '<label class="ol">Next step</label>' + inp("next_step", o.next_step, 'maxlength="500" placeholder="The one thing to do next"');
    h += '<div class="orow"><div><label class="ol">When</label><input type="date" data-ofield="due" value="' + esc(o.due) + '"></div>' +
      (D.boards.length > 1 ? '<div><label class="ol">Board</label><select data-oboard>' + D.boards.map(function (b) {
        return '<option value="' + b.id + '"' + (b.id === D.board ? " selected" : "") + ">" + esc(b.name) + "</option>";
      }).join("") + "</select></div>" : "") +
      '<div><label class="ol">Where it is</label><select data-ostage>' + D.stages.map(function (s) {
        return '<option value="' + esc(s[0]) + '"' + (s[0] === stageNow ? " selected" : "") + ">" + esc(s[1]) + "</option>";
      }).join("") + "</select></div>";
    if (closed || PENDING) {
      h += '<div><label class="ol">Outcome</label><select data-ooutcome>' + (o.outcome ? "" : '<option value="" selected>Choose…</option>') + D.outcomes.map(function (x) {
        return '<option value="' + esc(x[0]) + '"' + (x[0] === o.outcome ? " selected" : "") + ">" + esc(x[1]) + "</option>";
      }).join("") + "</select></div>";
    }
    h += "</div>" + (PENDING ? '<div class="pwarn">Pick an outcome to close it.</div>' : "");
    h += '<label class="ol">Notes</label><textarea data-ofield="notes" maxlength="10000"' + (FAILED.notes ? ' class="bad"' : "") + ">" + esc(o.notes) + "</textarea>";
    if (o.conversations && o.conversations.length) h += '<label class="ol">Conversations</label>' + convLines(o);
    h += '<div class="oact"><span class="at">' + (closed ? "Closed " + esc(fmtDay(o.closed)) + (o.outcome ? " · " + esc(outcomeLabel(o.outcome)) : "") : "Since " + esc(fmtDay(o.created))) +
      '</span><span class="sp"></span>' + mailLink(o) + "</div>";
    h += '<button type="button" class="oppdel" data-act="archive" title="Take it off the board. It stays on the contact card under Archived, with its notes.">Archive opportunity</button>' + '<button type="button" class="oppdel" data-act="delete" title="Delete this one opportunity. Undo stays on screen for a while.">Delete opportunity</button></div>';
    return h;
  }
  function oppArchivedView(o, c) {
    var rr = function (k, v) { return v ? '<label class="ol">' + k + '</label><div class="oro">' + esc(v) + "</div>" : ""; };
    return '<div class="opp gone" id="opp-' + o.id + '"><div class="oarch">Archived. Off the board; everything on it is kept.</div>' +
      rr("Title", o.title || "(unnamed)") + rr("With", contactLabel(c)) + rr("Organisation", o.org || (c && c.company) || "") +
      rr("Where it got to", stageLabel(o.stage) + (isFinal(o.stage) && o.outcome ? " · " + outcomeLabel(o.outcome) : "")) +
      rr("Next step", o.next_step) + rr("When", o.due) +
      (o.notes ? '<label class="ol">Notes</label><div class="oro onotes">' + esc(o.notes) + "</div>" : "") +
      '<div class="oact"><span class="at">Since ' + esc(fmtDay(o.created)) + '</span><span class="sp"></span>' + mailLink(o) +
      '<button type="button" class="btn primary" data-act="unarchive" title="Back on the board, at the bottom of ' + esc(stageLabel(o.stage)) + '">Back on the board</button></div>' +
      '<button type="button" class="oppdel" data-act="delete" title="Delete this one opportunity. Undo stays on screen for a while.">Delete opportunity</button></div>';
  }
  function drawOpp() {
    var o = detail;
    if (!o || CARD) return;                           // a contact card is showing: the opportunity redraws when you go back
    var c = C[o.contact_id], editing = EDIT && !o.archived;
    $("dTitle").textContent = o.title || "(unnamed)";
    var back = $("dBack");
    if (c) { back.textContent = "‹ " + contactLabel(c); back.hidden = false; back.setAttribute("data-contact", c.id); } else back.hidden = true;
    var kept = {};                                    // text whose save failed or is still on its way survives a redraw
    Array.prototype.forEach.call(document.querySelectorAll("#dBody [data-ofield]"), function (f) {
      var k = f.getAttribute("data-ofield");
      if (editing && (FAILED[k] || SAVING[k])) kept[k] = f.value;
    });
    $("dBody").innerHTML = '<div class="fsec">Opportunity</div>' + (o.archived ? oppArchivedView(o, c) : editing ? oppEditor(o, c) : oppView(o, c));
    Object.keys(kept).forEach(function (k) {
      var f = document.querySelector('#dBody [data-ofield="' + k + '"]');
      if (f) { f.value = kept[k]; if (FAILED[k]) f.classList.add("bad"); }
    });
    $("dEdit").hidden = editing || o.archived;
    $("dFoot").hidden = !editing;
    $("dSave").disabled = false; $("dSave").textContent = "Done";
    $("dRevert").hidden = true;
    $("dState").textContent = "opportunity · " + (o.archived ? "archived" : stageLabel(o.stage).toLowerCase()) + (editing ? " · saves as you go" : "");
  }

  /* One field, one write; the typed text stays in the box whether it saved or not. */
  function saveField(input) {
    var key = input.getAttribute("data-ofield"), id = OPP;
    var data = {}; data[key] = input.value; if (key === "discipline") data.set_discipline = "1";
    if (key === "title" && !input.value.trim()) { toast("bad", "Say what it is", "An opportunity needs a title."); FAILED[key] = true; input.classList.add("bad"); return; }
    var was = detail[key === "org_name" ? "org" : key];
    if (input.value.replace(/\r\n/g, "\n").trim() === String(was || "").trim()) { delete FAILED[key]; input.classList.remove("bad"); return; }
    var run = post("/m/api/projects/" + id + "/edit", data).then(function (r) {
      delete FAILED[key]; input.classList.remove("bad");
      if (OPP === id) { detail = r.project; $("dTitle").textContent = detail.title; }
      toast("ok", "Saved", r.project.title + "\n" + ({ title: "Title", org_name: "Organisation", next_step: "Next step", due: "When", notes: "Notes", discipline: "Discipline" }[key]) + " saved.", [["Undo", function () {
        post(r.undo).then(function () { return refresh(); }).then(function () { return reloadDetail(); }).catch(function (e) { failed(e); });
      }]]);
      return refresh();
    }).catch(function (err) {
      FAILED[key] = true; input.classList.add("bad");     // the text stays; the panel stays open
      toast("bad", "Not saved", (err.detail ? err.detail + " " : "") + "Your text is still in the box. Try again.");
    }).then(function () { if (SAVING[key] === run) delete SAVING[key]; });
    SAVING[key] = run;
    return run;
  }
  function changeStage(select) {
    var id = OPP, to = select.value;
    if (isFinal(to)) {
      if (!detail.outcome) { PENDING = true; drawOpp(); var s = document.querySelector("[data-ooutcome]"); if (s) s.focus(); return; }
      return moveOpp(id, D.final, detail.outcome);
    }
    PENDING = false;
    moveOpp(id, to, "");
  }
  function changeOutcome(select) {
    if (!select.value) return;
    moveOpp(OPP, D.final, select.value);
  }
  function changeWho(input) {
    var who = input.value.trim(), id = OPP;
    if (!who || who === input.getAttribute("data-name")) { input.value = input.getAttribute("data-name"); return; }
    var cid = pickId(who);
    if (!cid) {
      toast("bad", "Who is that?", who + "\nis not a contact in the CRM. Pick one from the list.");
      input.value = input.getAttribute("data-name");
      return;
    }
    var from = detail.contact_id;
    post("/m/api/projects/" + id + "/edit", { contact_id: String(cid) }).then(function (r) {
      detail = r.project;
      toast("ok", "Moved", r.project.title + "\nNow with " + who + ".", [["Undo", function () {
        post(r.undo).then(refresh).then(reloadDetail).catch(failed);
      }]]);
      drawOpp();
      return refresh();
    }).catch(function (err) { failed(err); input.value = input.getAttribute("data-name"); });
  }
  function fillWho(input) {
    var list = $("oppContacts-" + OPP);
    if (list) list.innerHTML = pickLabels().map(function (l) { return '<option value="' + esc(l) + '"></option>'; }).join("");
    input.select();
  }

  function archive(on) {
    var id = OPP, o = detail;
    if (on && (Object.keys(FAILED).length || Object.keys(SAVING).length)) {
      toast("bad", "Not archived yet", "Some changes in this panel are not saved. Save or fix them first so nothing typed is lost.");
      return;
    }
    post("/m/api/projects/" + id + (on ? "/archive" : "/unarchive")).then(function (r) {
      toast("ok", on ? "Archived" : "Back on the board", (o.title || "(unnamed)") + (on ? "\nOff the board; on the contact card under Archived." : "\nIn " + stageLabel(o.stage) + "."),
        [["Undo", function () {
          post(r.undo).then(refresh).then(function () { if (!on) return null; return openOpp(id); }).catch(function (e) { failed(e); refresh(); });
        }]]);
      if (on) closeOpp(true); else { detail = r.project; drawOpp(); }
      return refresh();
    }).catch(function (e) { failed(e, on ? "Not archived" : "Not brought back"); });
  }

  /* One opportunity can be deleted, from its card and from an archived card. Ask first; Undo brings it back. */
  function askDelete() {
    var id = OPP, o = detail;
    if (!id || !o) return;
    askModal("Delete this opportunity?", (o.title || "(unnamed)") + "\nIt leaves the board and the contact card. Undo is offered right after.",
      [{ label: "Keep it", safe: true }, { label: "Delete", cls: "danger", fn: function () {
        post("/m/api/projects/" + id + "/delete").then(function (r) {
          closeOpp(true);
          toast("ok", "Deleted", (o.title || "(unnamed)") + "\nGone from the board.", [["Undo", function () {
            post(r.undo).then(refresh).catch(function (e) { failed(e, "Not brought back"); refresh(); });
          }]], 15000);
          return refresh();
        }).catch(function (e) { failed(e, "Not deleted"); });
      } }]);
  }

  /* ---- events ---- */
  /* Clicking outside the panel saves what you typed and closes it, like the Mac. Both the press and the click
     must be outside (the panel redraws on blur, which can detach the element that was pressed). */
  var DOWN_OUTSIDE = false;
  function outsidePanel(t) {
    if (!t || !t.closest || !t.isConnected) return false;
    if (!$("panel").classList.contains("on")) return false;
    /* the header's own links and buttons are not "outside"; its plain title and empty space are */
    return !t.closest("#panel, #modal, #mscrim, #toasts, .moveto, [data-modal], .menu, .mmore, header a, header button, header summary, header input, header label, header select, .mpanel");
  }
  document.addEventListener("pointerdown", function (e) { DOWN_OUTSIDE = outsidePanel(e.target); }, true);
  document.addEventListener("click", function (e) {
    var t = e.target;
    if (DOWN_OUTSIDE && outsidePanel(t) && !t.closest(".pcard[data-opp], a[data-contact]")) {
      /* The Mac (build_app.py:9910-9925): the press does its own work first, and only a press that left the same
         thing open closes the panel. A first click away from the panel is never swallowed. */
      var was = { opp: OPP, card: CARD };
      setTimeout(function () {
        if (!$("panel").classList.contains("on") || $("modal").classList.contains("on")) return;
        if (OPP !== was.opp || CARD !== was.card) return;
        closeOpp();                                   // flushes the field being typed in, waits for saves, asks only if one failed
      }, 0);
    }
    DOWN_OUTSIDE = false;
    var nc = t.closest && t.closest("[data-ncon], [data-ncoff]");
    if (nc && DIALOG) {                                 // the two faces of "With": typed text is kept either way
      e.preventDefault();
      var d = readDialog(); d.newContact = nc.hasAttribute("data-ncon");
      oppDialog(d);
      var f0 = $(d.newContact ? "opp_ncname" : "opp_who"); if (f0) f0.focus();
      return;
    }
    var m = t.closest("[data-modal]");
    if (m) { modalPick(parseInt(m.getAttribute("data-modal"), 10)); return; }
    if (t.id === "mscrim") { dismissModal(); return; }
    if (t.closest("#pArch")) { setArch(!ARCH); return; }
    var bt = t.closest && t.closest("[data-board]");
    if (bt) { BOARD = bt.getAttribute("data-board"); closeOpp(true); ARCH = false; load(); return; }
    if (t.closest("#newOpp")) { if (D) oppDialog({}); return; }       // not before the board has loaded
    if (t.closest("#dClose")) { closeOpp(); return; }
    if (t.closest("#dEdit")) { EDIT = true; drawOpp(); var f = document.querySelector("[data-ofield=title]"); if (f) f.focus(); return; }
    if (t.closest("#dSave")) {
      flushActive();
      settle().then(function () {                     // leave edit mode only once every save has landed
        var bad = Object.keys(FAILED);
        if (bad.length) {
          toast("bad", "Not saved yet", "Some changes did not save. They are still in the fields. Fix them or press Done again.");
          var f = document.querySelector('[data-ofield="' + bad[0] + '"]'); if (f) f.focus();
          return;
        }
        EDIT = false; PENDING = false; drawOpp();
      });
      return;
    }
    if (t.closest("#dBack")) {
      if (CARD && OPP) backToOpp();
      else if ($("dBack").getAttribute("data-contact")) openContactCard(parseInt($("dBack").getAttribute("data-contact"), 10));
      return;
    }
    var oo = t.closest("[data-openopp]");
    if (oo) { e.preventDefault(); openOpp(parseInt(oo.getAttribute("data-openopp"), 10)); return; }
    var link = t.closest("a");
    if (link && link.closest(".pcard") && !link.hasAttribute("data-contact")) return;   // Open mail / Open contact: plain links
    if (link && link.hasAttribute("data-contact")) {                                    // the contact card opens beside the board
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;              // a new tab still goes to the CRM
      e.preventDefault(); openContactCard(parseInt(link.getAttribute("data-contact"), 10)); return;
    }
    var a2 = t.closest("[data-act]");
    if (a2) {
      var act = a2.getAttribute("data-act"), id = parseInt(a2.getAttribute("data-id"), 10);
      if (act === "close-as") { CLOSING = null; moveOpp(id, D.final, a2.getAttribute("data-outcome")); }
      else if (act === "close-cancel") { CLOSING = null; renderPipeline(); }
      else if (act === "reopen") moveOpp(id, liveFirst(), "");
      else if (act === "promote-contact") promoteContact(id);
      else if (act === "promote-mail") promoteMail(id);
      else if (act === "card-edit") { CEDIT = true; drawCard(CDATA); var f1 = document.querySelector("[data-cfield=name]"); if (f1) f1.focus(); }
      else if (act === "card-save") saveCard();
      else if (act === "card-cancel") { CEDIT = false; drawCard(CDATA); }
      else if (act === "archive") archive(true);
      else if (act === "unarchive") archive(false);
      else if (act === "delete") askDelete();
      return;
    }
    if (t.closest(".pact") || t.closest(".moveto")) return;
    var card = t.closest(".pcard[data-opp]");
    if (card) openOpp(parseInt(card.getAttribute("data-opp"), 10));
  });
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.id === "pdisc") { renderPipeline(); return; }
    if (t.id === "opp_disc") { SEED.discTouched = true; return; }
    if (t.matches("[data-moveto]")) {
      var id = parseInt(t.getAttribute("data-moveto"), 10), to = t.value;
      t.value = "";
      if (!to) return;
      if (isFinal(to)) askClosing(id); else moveOpp(id, to, "");
      return;
    }
    if (!detail) return;
    if (t.matches("[data-odisc]")) { t.setAttribute("data-ofield", "discipline"); saveField(t); t.removeAttribute("data-ofield"); }
    else if (t.matches("[data-ofield]")) saveField(t);
    else if (t.matches("[data-oboard]")) {
      var oid = OPP;
      if (String(t.value) === BOARD) return;
      post("/m/api/projects/" + oid + "/board", { board_id: t.value }).then(function (r) {
        toast("ok", "Moved to another board", (detail.title || "") + "\nIt kept its place by position.", [["Undo", function () {
          post(r.undo).then(function () { return load(); }).then(function () { return reloadDetail(); }).catch(function (e) { failed(e); });
        }]]);
        BOARD = t.value; return load().then(function () { return reloadDetail(); });
      }).catch(function (e) { failed(e); t.value = BOARD; });
    }
    else if (t.matches("[data-ostage]")) changeStage(t);
    else if (t.matches("[data-ooutcome]")) changeOutcome(t);
    else if (t.matches("[data-owho]")) changeWho(t);
  });
  document.addEventListener("input", function (e) {
    if (e.target.id === "pq") renderPipeline();
    else if (e.target.matches && e.target.matches("[data-ofield]")) e.target.classList.remove("bad");
  });
  document.addEventListener("focusin", function (e) { if (e.target.matches && e.target.matches("[data-owho]")) fillWho(e.target); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      if ($("modal").classList.contains("on")) dismissModal();
      else if (CLOSING) { CLOSING = null; renderPipeline(); }
      else if ($("panel").classList.contains("on")) closeOpp();
    } else if (e.key === "Enter" && e.target.matches && e.target.matches(".pcard[data-opp]")) {
      openOpp(parseInt(e.target.getAttribute("data-opp"), 10));
    }
  });

  function syncHeaderOffset() {
    var h = document.querySelector("header");
    if (h) document.documentElement.style.setProperty("--hdr", h.getBoundingClientRect().height + "px");
  }
  window.addEventListener("resize", syncHeaderOffset);
  window.addEventListener("load", syncHeaderOffset);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(syncHeaderOffset);
  syncHeaderOffset();
  document.body.classList.add("boardwide");
  load();
})();
