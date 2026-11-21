/* The Mac's reminder cards, on every /m/ page: one card on the left for each due message you put off, contact
   follow-up date and opportunity next step. A card has no timer: only Done or New date clears it.
   Built with textContent only (CSP: no inline script, no innerHTML from mail). */
(function () {
  "use strict";
  var body = document.body;
  if (!body || body.getAttribute("data-cards") !== "1") return;
  var csrf = body.getAttribute("data-csrf") || "";

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function post(url, data) {
    var b = new URLSearchParams(data || {});
    b.set("csrf_token", csrf);
    return fetch(url, { method: "POST", credentials: "same-origin", body: b, headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http " + r.status); return r.json().catch(function () { return {}; }); });
  }
  function host() {
    var h = document.getElementById("toasts");
    if (!h) { h = el("div", "toasts"); h.id = "toasts"; h.setAttribute("aria-live", "polite"); document.body.appendChild(h); }
    return h;
  }
  /* A short notice (the page's own toast function belongs to each page's script). */
  function note(kind, title, text, undo) {
    var t = el("div", "toast " + kind), tt = el("div", "tt", title);
    t.appendChild(tt);
    if (text) t.appendChild(el("div", "tx", text));
    function drop() { t.classList.add("out"); setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200); }
    if (undo) {
      var a = el("div", "tact"), b = el("button", "tbtn", "Undo"); b.type = "button";
      b.addEventListener("click", function () { post(undo).then(function () { drop(); show(); }).catch(function () {}); });
      a.appendChild(b); t.appendChild(a);
    }
    host().appendChild(t);
    setTimeout(drop, 30000);
  }
  function failed() { note("bad", "That did not work", "Nothing was changed. Try again."); }
  function words(iso, today) {
    if (!iso) return "";
    var a = Date.UTC.apply(null, iso.split("-").map(function (n, i) { return i === 1 ? n - 1 : +n; }));
    var b = Date.UTC.apply(null, today.split("-").map(function (n, i) { return i === 1 ? n - 1 : +n; }));
    var d = Math.round((a - b) / 86400000);
    return isNaN(d) ? "" : d === 0 ? "today" : d === 1 ? "tomorrow" : d === -1 ? "1 day overdue" : d < 0 ? (-d) + " days overdue" : "in " + d + " days";
  }
  function gone(key) {
    var c = document.getElementById("rem-" + key);
    if (c && c.parentNode) c.parentNode.removeChild(c);
  }

  /* ---- New date: the page's own dialog (#modal), a date box that must be after today ---- */
  function newDate(item, today, done) {
    var modal = document.getElementById("modal");
    if (!modal) return;
    var inp = el("input", "rmdate"); inp.type = "date"; inp.setAttribute("aria-label", "New date");
    var d = new Date(Date.UTC.apply(null, today.split("-").map(function (n, i) { return i === 1 ? n - 1 : +n; })) + 86400000);
    inp.min = d.toISOString().slice(0, 10); inp.value = inp.min;
    var box = el("div", "rmsheet");
    box.appendChild(el("p", "hint", "Pick the day this comes back."));
    box.appendChild(inp);
    function close() { document.getElementById("mscrim").classList.remove("on"); modal.classList.remove("on"); }
    document.getElementById("mTitle").textContent = "New date";
    var mb = document.getElementById("mBody"); mb.textContent = ""; mb.appendChild(box);
    var foot = document.getElementById("mFoot"); foot.textContent = "";
    var ok = el("button", "btn primary", "Set date"); ok.type = "button";
    ok.addEventListener("click", function () { if (!inp.value) return; close(); done(inp.value); });
    var no = el("button", "btn", "Cancel"); no.type = "button";
    no.addEventListener("click", close);
    foot.appendChild(ok); foot.appendChild(no);
    document.getElementById("mscrim").classList.add("on"); modal.classList.add("on");
    inp.focus();
  }

  var DONE = { mail: function (it) { return post("/m/api/messages/" + it.id + "/done"); },
               contact: function (it) { return post("/m/api/contacts/" + it.id + "/edit", { follow_up: "" }); },
               opp: function (it) { return post("/m/api/projects/" + it.id + "/edit", { due: "" }); } };
  var REDATE = { mail: function (it, v) { return post("/m/api/messages/" + it.id + "/later", { choice: "date", date: v }); },
                 contact: function (it, v) { return post("/m/api/contacts/" + it.id + "/edit", { follow_up: v }); },
                 opp: function (it, v) { return post("/m/api/projects/" + it.id + "/edit", { due: v }); } };
  var DONE_HINT = { mail: "It leaves the digest. Your mailbox is not changed.",
                    contact: "Clear the date. Only the reminder goes; the contact is untouched.",
                    opp: "Clear the date. The opportunity and its next step stay on the board." };

  function card(it, today) {
    var c = el("div", "toast rem"); c.id = "rem-" + it.key;
    var tt = el("div", "tt", it.title);
    if (it.when) tt.appendChild(el("span", "rwhen", words(it.when, today)));
    c.appendChild(tt);
    var tx = el("div", "tx");
    if (it.show) { var a = el("a", "", it.who); a.href = it.show; tx.appendChild(a); } else tx.appendChild(document.createTextNode(it.who));
    if (it.text) {
      if (it.kind === "opp") tx.appendChild(el("div", "tnext", it.text));
      else tx.appendChild(document.createTextNode(" · " + it.text));
    }
    c.appendChild(tx);
    var acts = el("div", "tact");
    var open = it.open ? el("a", "tbtn", "Open mail") : el("button", "tbtn", "Open mail");
    if (it.open) open.href = it.open; else { open.type = "button"; open.disabled = true; open.title = "No mail on record for this"; }
    acts.appendChild(open);
    var done = el("button", "tbtn", "Done"); done.type = "button"; done.title = DONE_HINT[it.kind];
    done.addEventListener("click", function () {
      DONE[it.kind](it).then(function (r) {
        gone(it.key);
        note("ok", it.kind === "contact" ? "Reminder cleared" : "Done", it.kind === "contact" ? it.who + " had " + it.when : "", r && r.undo ? r.undo : "");
      }).catch(failed);
    });
    acts.appendChild(done);
    var nd = el("button", "tbtn", "New date"); nd.type = "button"; nd.title = "Pick the next date";
    nd.addEventListener("click", function () {
      newDate(it, today, function (v) {
        REDATE[it.kind](it, v).then(function (r) { gone(it.key); note("ok", "Reminder set", it.who + "\n" + v + " — " + words(v, today), r && r.undo ? r.undo : ""); }).catch(failed);
      });
    });
    acts.appendChild(nd);
    if (it.show) { var sc = el("a", "tbtn", "Show card"); sc.href = it.show; acts.appendChild(sc); }
    c.appendChild(acts);
    return c;
  }

  function show() {
    return fetch("/m/api/due", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http"); return r.json(); })
      .then(function (d) {
        var h = host(), want = {};
        d.items.forEach(function (it) { want["rem-" + it.key] = 1; });
        [].forEach.call(h.querySelectorAll(".toast.rem"), function (c) { if (!want[c.id]) c.parentNode.removeChild(c); });
        d.items.forEach(function (it) { if (!document.getElementById("rem-" + it.key)) h.appendChild(card(it, d.today)); });
      })
      .catch(function () { /* the cards are a convenience: a failure shows nothing and the page works */ });
  }
  show();
  window.mrRemindersRefresh = show;      /* other scripts call this after they change a date */
  document.addEventListener("visibilitychange", function () { if (!document.hidden) show(); });
})();
