/* Digest view (carbon copy of the Mac page), step 38b: buckets, threads that fold, message cards.
   Everything is built with textContent (CSP: no inline script, no innerHTML from mail). */
(function () {
  "use strict";
  var csrf = document.body.getAttribute("data-csrf") || "";
  var D = null, off = {}, doneIds = {}, toastN = 0;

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
  function when(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d)) return "";
    return d.toLocaleDateString(undefined, { day: "numeric", month: "short" }) + " " +
      d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }

  /* ---- toasts (left column, like the Mac) ---- */
  function toast(kind, title, text, actions) {
    var host = document.getElementById("toasts");
    var t = el("div", "toast " + kind);
    var tt = el("div", "tt", title);
    var x = btn("tclose", "×", "Dismiss", function () { drop(); });
    x.setAttribute("aria-label", "Dismiss");
    tt.appendChild(x);
    t.appendChild(tt);
    if (text) t.appendChild(el("div", "tx", text));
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
    setTimeout(drop, kind === "bad" ? 12000 : 8000);
  }
  function failed() { toast("bad", "That did not work", "Nothing was changed. Try again."); }

  /* ---- data ---- */
  function load() {
    return fetch("/m/api/digest", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http"); return r.json(); })
      .then(function (d) { D = d; render(); })
      .catch(function () { document.getElementById("lede").textContent = "Could not load. Reload the page."; });
  }
  function live(items) { return items.filter(function (r) { return !doneIds[r.id]; }); }

  /* ---- lede, sub, pills ---- */
  function header() {
    var need = live(D.buckets[0].items).filter(function (r) { return !r.back; }).length;
    var all = 0, unread = 0;
    D.buckets.forEach(function (b) {
      live(b.items).forEach(function (r) { all++; if (r.unread) unread++; });
    });
    var lede = document.getElementById("lede"), sub = document.getElementById("sub");
    lede.textContent = ""; sub.textContent = "";
    if (!D.mailboxes) {
      lede.appendChild(el("b", "", "Add your first mailbox."));
      sub.textContent = "Mailroom reads your mail and changes nothing in it.";
      return;
    }
    if (all) {
      lede.appendChild(el("b", "", need + (need === 1 ? " thread needs" : " threads need") + " you."));
      lede.appendChild(document.createTextNode(" " + unread + " unread in what you are showing."));
    } else {
      lede.appendChild(el("b", "", "Nothing left."));
      lede.appendChild(document.createTextNode(" Everything is handled."));
    }
    sub.textContent = D.summary ? D.summary + "." : "";
    if (D.later) {
      var l = el("b", "", D.later + " put off");
      sub.appendChild(document.createTextNode(" "));
      sub.appendChild(l);
      sub.appendChild(document.createTextNode(" until a morning you picked."));
    }
  }
  function pills() {
    var box = document.getElementById("pills");
    box.textContent = "";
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
      lbl.appendChild(el("span", "nm", b.name));
      lbl.appendChild(document.createTextNode(" "));
      lbl.appendChild(el("b", "", String(n)));
      lbl.addEventListener("click", function () {
        var s = document.getElementById("b-" + b.id);
        if (s) s.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      p.appendChild(dot); p.appendChild(lbl);
      box.appendChild(p);
    });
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
      toast("ok", "Back on " + r.date, "It comes back in the same place.",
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
  function card(r) {
    var m = el("div", "msg" + (r.waiting || r.back ? " hot" : ""));
    m.id = "m" + r.id;
    var row = el("div", "row");
    row.appendChild(el("div", "av", r.initials));
    var mid = el("div", "mid");
    var top = el("div", "top");
    top.appendChild(el("span", "who", r.from));
    if (r.unread) top.appendChild(tag("unread", "unread"));
    if (r.waiting) top.appendChild(tag("", r.waiting));
    top.appendChild(tag("acct", r.mailbox));
    if (r.back) top.appendChild(tag("back", "back"));
    top.appendChild(el("span", "when", when(r.date)));
    mid.appendChild(top);
    mid.appendChild(el("div", "subj", r.subject));
    if (r.preview) mid.appendChild(el("div", "snip", r.preview));
    row.appendChild(mid);

    var acts = el("div", "acts");
    acts.addEventListener("click", function (e) { e.stopPropagation(); });
    if (r.contact_id) {
      var crm = el("a", "act crm", "CRM"); crm.href = "/contacts/" + r.contact_id;
      crm.title = "Open this contact in the CRM"; acts.appendChild(crm);
    }
    var mail = el("a", "act mail", "Mail"); mail.href = "/messages/" + r.id;
    mail.title = "Open this message on its own page"; acts.appendChild(mail);
    var needs = !!(r.waiting || r.back);   /* Done / Remind me only act on conversations that wait on you */
    if (needs) acts.appendChild(btn("act later", "Remind me", "Take this out of the digest until a morning you pick. It comes back in the same place.",
      function () { laterMenu(r, mid); }));
    if (!D.demo) acts.appendChild(btn("act track", "+ Opp", "Track this as a project on the Pipeline board", function () { track(r); }));
    if (needs) acts.appendChild(btn("act tick", "Handled", "Done: it leaves your digest. Your mailbox is not changed.",
      function () { markDone([r.id], r.id); }));
    row.appendChild(acts);
    m.appendChild(row);

    var body = el("div", "body");
    var mb = el("div", "mbody");
    var pre = el("pre", "txt", "");
    mb.appendChild(pre);
    var rl = el("a", "act", "Reply"); rl.href = "/messages/" + r.id + "/reply";
    mb.appendChild(rl);
    body.appendChild(mb);
    m.appendChild(body);

    row.addEventListener("click", function () { toggle(m, r, pre); });
    return m;
  }
  function toggle(m, r, pre) {
    var open = m.classList.toggle("expanded");
    if (open && !pre.getAttribute("data-loaded")) {
      pre.textContent = "Loading…";
      fetch("/m/api/messages/" + r.id, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (x) { if (!x.ok) throw new Error("http"); return x.json(); })
        .then(function (d) {
          pre.textContent = d.error || d.text || "No plain-text body.";
          pre.setAttribute("data-loaded", "1");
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
    var unread = g.filter(function (r) { return r.unread; }).length;
    if (unread) top.appendChild(tag("unread", unread + " unread"));
    top.appendChild(el("span", "when", when(head.date)));
    mid.appendChild(top);
    mid.appendChild(el("div", "subj", head.subject));
    if (head.preview) mid.appendChild(el("div", "snip", head.preview));
    th.appendChild(mid);
    var acts = el("div", "acts");
    if (g.some(function (r) { return r.waiting || r.back; }))
      acts.appendChild(btn("act tick", "All handled", "Mark the whole thread done",
        function () { markDone(g.map(function (r) { return r.id; }), head.id); }));
    th.appendChild(acts);
    th.addEventListener("click", function () { t.classList.toggle("unfolded"); });
    t.appendChild(th);
    var tm = el("div", "tmsgs");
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
    if (!any) list.appendChild(el("p", "empty", D.mailboxes ? "Everything is handled. Nothing is waiting on you." : ""));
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
  load();
})();
