/* The Mac's reminder cards, on every /m/ page: one card on the left for each contact date and opportunity next step
   that is due. A card has no timer: only Done (or, for a person, New date) clears it. Mail you put off is not a card:
   it comes back in its own place with a "back" tag. The same file answers the buttons of Settings > Reminders.
   Built with textContent only (CSP: no inline script, no innerHTML from mail). */
(function () {
  "use strict";
  var body = document.body;
  if (!body) return;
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
  /* A short notice (the page's own toast function belongs to each page's script). `undo` is a URL or a function. */
  function note(kind, title, text, undo) {
    var t = el("div", "toast " + kind), tt = el("div", "tt", title);
    t.appendChild(tt);
    if (text) t.appendChild(el("div", "tx", text));
    function drop() { t.classList.add("out"); setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200); }
    if (undo) {
      var a = el("div", "tact"), b = el("button", "tbtn", "Undo"); b.type = "button";
      b.addEventListener("click", function () {
        (typeof undo === "function" ? undo() : post(undo)).then(function () { drop(); show(); }).catch(function () {});
      });
      a.appendChild(b); t.appendChild(a);
    }
    host().appendChild(t);
    setTimeout(drop, 12000);
  }
  function failed() { note("bad", "Not saved", "Nothing was changed. Try again."); }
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

  var DONE = { contact: function (it) { return post("/m/api/contacts/" + it.id + "/edit", { follow_up: "" }); },
               opp: function (it) { return post("/m/api/projects/" + it.id + "/edit", { due: "" }); } };
  var DONE_HINT = { contact: "Clear the date. Only the reminder goes; the contact is untouched.",
                    opp: "Clear the date. The opportunity and its next step stay on the board." };

  function card(it, today) {
    var c = el("div", "toast rem"); c.id = "rem-" + it.key;
    var tt = el("div", "tt", it.title);
    if (it.when) tt.appendChild(el("span", "rwhen", words(it.when, today)));
    c.appendChild(tt);
    var tx = el("div", "tx");
    var link = it.kind === "opp" ? it.contact : it.show;
    if (link) { var a = el("a", "", it.who); a.href = link; a.title = "Open this contact"; tx.appendChild(a); } else tx.appendChild(document.createTextNode(it.who));
    if (it.text) {
      tx.appendChild(document.createTextNode(" · " + it.text));
      if (it.kind === "opp" && it.next) tx.appendChild(el("div", "tnext", it.next));
    }
    c.appendChild(tx);
    var acts = el("div", "tact");
    var open = it.open ? el("a", "tbtn", "Open mail") : el("button", "tbtn", "Open mail");
    if (it.open) open.href = it.open; else { open.type = "button"; open.disabled = true; }
    open.title = it.open_title || "No mail on record for this";
    acts.appendChild(open);
    var done = el("button", "tbtn", "Done"); done.type = "button"; done.title = DONE_HINT[it.kind];
    done.addEventListener("click", function () {
      DONE[it.kind](it).then(function (r) {
        gone(it.key);
        if (it.kind === "contact") note("ok", "Reminder cleared", it.who + " had " + it.when + ".", r && r.undo ? r.undo : "");
        else note("ok", "Date cleared", it.text || it.who, r && r.undo ? r.undo : "");
      }).catch(failed);
    });
    acts.appendChild(done);
    if (it.kind === "contact") {                         /* New date: the contact opens, to pick the next date there */
      var nd = el("a", "tbtn", "New date"); nd.href = it.show; nd.title = "Open the contact and pick the next date";
      acts.appendChild(nd);
    } else if (it.show) {
      var sc = el("a", "tbtn", "Show card"); sc.href = it.show; sc.title = "Show the card on the board";
      acts.appendChild(sc);
    }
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

  /* ---- Settings > Reminders: Bring it back / Clear (mail) and Done (people) ---- */
  document.addEventListener("click", function (e) {
    var m = e.target.closest && e.target.closest("[data-rem-clear]");
    if (m) {
      var id = m.getAttribute("data-rem-clear"), mid = m.getAttribute("data-mid"), date = m.getAttribute("data-date"),
          subject = m.getAttribute("data-subject") || "";
      m.disabled = true;
      post("/m/api/reminders/" + id + "/undo").then(function () {
        var row = document.getElementById("rr-m" + id);
        if (row && row.parentNode) row.parentNode.removeChild(row);
        note("ok", "Reminder cleared", (subject || "That message") + "\nBack in the digest now.", function () {
          return post("/m/api/messages/" + mid + "/later", { choice: "date", date: date, restore: "yes" })
            .then(function (r) { setTimeout(function () { location.reload(); }, 400); return r; });
        });
      }).catch(function () { m.disabled = false; note("bad", "Reminder unchanged", "Nothing was changed. Try again."); });
      return;
    }
    var p = e.target.closest && e.target.closest("[data-rem-done]");
    if (p) {
      var cid = p.getAttribute("data-rem-done"), name = p.getAttribute("data-name") || "", was = p.getAttribute("data-date") || "";
      p.disabled = true;
      post("/m/api/contacts/" + cid + "/edit", { follow_up: "" }).then(function (r) {
        var row = document.getElementById("rr-c" + cid);
        if (row && row.parentNode) row.parentNode.removeChild(row);
        note("ok", "Reminder cleared", name + " had " + was + ".", function () {
          return post(r.undo).then(function (x) { setTimeout(function () { location.reload(); }, 400); return x; });
        });
      }).catch(function () { p.disabled = false; failed(); });
    }
  });

  if (body.getAttribute("data-cards") === "1") {
    show();
    window.mrRemindersRefresh = show;      /* other scripts call this after they change a date */
    document.addEventListener("visibilitychange", function () { if (!document.hidden) show(); });
  }
})();
