/* Settings > Categories (slice 43): your own categories and their rules. Built with textContent only (CSP: no
   inline script or style, no HTML strings). Each field saves on its own and an undo covers only that change; when
   a save fails the typed text stays in the box and the reason is shown next to it. */
(function () {
  "use strict";
  var root = document.getElementById("catroot");
  if (!root) return;
  var csrf = document.body.getAttribute("data-csrf") || "";
  var D = null, meta = null, busy = false;
  var status = document.createElement("div");
  status.className = "catstatus"; status.setAttribute("role", "status");

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function api(url, data) {
    var body = new URLSearchParams(data || {});
    body.set("csrf_token", csrf);
    return fetch(url, { method: "POST", credentials: "same-origin", body: body,
      headers: { Accept: "application/json", "X-CSRF-Token": csrf } }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok && !j.error) j.error = "That did not work (" + r.status + ").";
        j.ok = r.ok && j.ok !== false;
        return j;
      });
    });
  }
  function say(text, undo) {
    status.textContent = "";
    status.appendChild(document.createTextNode(text + " "));
    if (undo) {
      var u = el("button", "fixb", "Undo"); u.type = "button";
      u.addEventListener("click", function () {
        api(undo).then(function (x) {
          if (x.ok) { D = x.categories; draw(); say("Undone."); } else say(x.error || "Could not undo that.");
        }).catch(function () { say("Could not undo that. Nothing was changed."); });
      });
      status.appendChild(u);
    }
  }
  /* One change: send it, then redraw from the server's answer. On failure nothing is redrawn, so drafts stay. */
  function change(url, data, said, field) {
    if (busy) return Promise.resolve();
    busy = true;
    return api(url, data).then(function (x) {
      busy = false;
      if (x.ok) { D = x.categories; draw(); say(said, x.undo); return x; }
      if (field) { field.setAttribute("aria-invalid", "true"); field.title = x.error || ""; }
      say(x.error || "That did not work. Nothing was changed.");
    }).catch(function () {
      busy = false;
      if (field) field.setAttribute("aria-invalid", "true");
      say("That did not work. Your text is still here; nothing was changed.");
    });
  }
  function labeled(text, node, id) {
    node.id = id;
    var l = el("label", "sr", text); l.setAttribute("for", id);
    var w = document.createElement("span"); w.appendChild(l); w.appendChild(node);
    return w;
  }
  function textField(c, key, label, max) {
    var i = el("input", "catin " + key); i.type = "text"; i.maxLength = max; i.value = c[key];
    i.addEventListener("change", function () {
      i.removeAttribute("aria-invalid");
      var d = {}; d[key] = i.value;
      change("/m/api/categories/" + c.id, d, "Saved.", i);
    });
    return labeled(label, i, "cat-" + key + "-" + c.id);
  }

  function ruleRow(c, r) {
    var row = el("div", "srow catrule");
    row.appendChild(el("span", "ssub", r.text));
    var x = el("button", "sdrop", "×"); x.type = "button";
    x.title = "Remove this rule"; x.setAttribute("aria-label", "Remove rule: " + r.text);
    x.addEventListener("click", function () { change("/m/api/category-rules/" + r.id + "/delete", {}, "Rule removed."); });
    row.appendChild(x);
    return row;
  }
  function addRule(c) {
    var f = el("form", "catadd");
    var sel = el("select", "catin"); sel.id = "cat-field-" + c.id;
    meta.fields.forEach(function (o) { var op = el("option", "", o.label); op.value = o.field; sel.appendChild(op); });
    var val = el("input", "catin"); val.type = "text"; val.maxLength = 100; val.id = "cat-value-" + c.id;
    var pick = el("select", "catin"); pick.id = "cat-pick-" + c.id;
    function fill() {
      var k = sel.value, list = null;
      if (k === "smart") list = meta.smart.map(function (s) { return [s.value, s.label]; });
      else if (k === "list_mail") list = [["yes", "yes"], ["no", "no"]];
      else if (k === "mailbox") list = meta.mailboxes.map(function (m) { return [String(m.id), m.label]; });
      else if (k === "contact_tag") list = (meta.tags || []).map(function (t) { return [t, t]; });      // your own tags (slice 44)
      pick.textContent = "";
      (list || []).forEach(function (p) { var op = el("option", "", p[1]); op.value = p[0]; pick.appendChild(op); });
      pick.hidden = !list; val.hidden = !!list;
      val.placeholder = ({ from_address: "name@example.com", from_domain: "example.com", to_address: "my address",
        subject_contains: "a word or phrase", preview_contains: "a word or phrase", contact_tag: "a tag" })[k] || "";
    }
    sel.addEventListener("change", fill);
    var go = el("button", "btn", "Add rule"); go.type = "submit";
    f.appendChild(labeled("Kind of rule", sel, sel.id)); f.appendChild(labeled("Value", val, val.id));
    f.appendChild(labeled("Choose", pick, pick.id)); f.appendChild(go);
    fill();
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      val.removeAttribute("aria-invalid");
      var v = pick.hidden ? val.value : pick.value;
      if (!v.trim()) { say("Type what to match first."); val.focus(); return; }
      change("/m/api/categories/" + c.id + "/rules", { field: sel.value, value: v }, "Rule added.", pick.hidden ? val : pick);
    });
    return f;
  }

  function card(c, normals, idx) {
    var box = el("div", "catcard");
    var head = el("div", "cathead");
    var sw = el("input", "catcolor"); sw.type = "color"; sw.value = c.color; sw.title = "Colour";
    sw.addEventListener("change", function () { change("/m/api/categories/" + c.id, { color: sw.value }, "Colour saved.", sw); });
    head.appendChild(labeled("Colour of " + c.name, sw, "cat-color-" + c.id));
    head.appendChild(textField(c, "name", "Name", 60));
    var tools = el("span", "cattools");
    if (c.kind === "normal") {
      var up = el("button", "fixb", "Up"), dn = el("button", "fixb", "Down");
      up.type = dn.type = "button";
      up.disabled = idx === 0; dn.disabled = idx === normals - 1;
      up.setAttribute("aria-label", "Move " + c.name + " up"); dn.setAttribute("aria-label", "Move " + c.name + " down");
      up.addEventListener("click", function () { change("/m/api/categories/" + c.id + "/move", { direction: "up" }, "Moved up."); });
      dn.addEventListener("click", function () { change("/m/api/categories/" + c.id + "/move", { direction: "down" }, "Moved down."); });
      tools.appendChild(up); tools.appendChild(dn);
    }
    if (c.kind !== "needs_you") {
      var hid = el("input"); hid.type = "checkbox"; hid.checked = c.hidden; hid.id = "cat-hide-" + c.id;
      hid.addEventListener("change", function () { change("/m/api/categories/" + c.id, { hidden: hid.checked ? "yes" : "no" }, hid.checked ? "Hidden from the Digest." : "Shown on the Digest."); });
      var hl = el("label", "cathide", " Hide on the Digest"); hl.setAttribute("for", hid.id); hl.insertBefore(hid, hl.firstChild);
      tools.appendChild(hl);
    }
    if (c.kind === "normal") {
      var del = el("button", "fixb", "Delete"); del.type = "button";
      del.setAttribute("aria-label", "Delete " + c.name);
      del.addEventListener("click", function () { change("/m/api/categories/" + c.id + "/delete", {}, "“" + c.name + "” deleted. Its mail is sorted again by the other rules."); });
      tools.appendChild(del);
    }
    head.appendChild(tools);
    box.appendChild(head);
    box.appendChild(textField(c, "note", "Short note", 200));
    if (c.kind === "needs_you") box.appendChild(el("p", "hint show", "Mail from people who know you and wait for your answer. It is decided by Mailroom, so it has no rules; you can rename and recolour it."));
    else if (c.kind === "catch_all") box.appendChild(el("p", "hint show", "Everything no category claimed. It has no rules and always stays last."));
    else {
      c.rules.forEach(function (r) { box.appendChild(ruleRow(c, r)); });
      if (!c.rules.length) box.appendChild(el("p", "hint show", "No rules yet: nothing lands here until you add one."));
      box.appendChild(addRule(c));
    }
    return box;
  }

  function newForm() {
    var f = el("form", "catnewrow");
    var n = el("input", "catin"); n.type = "text"; n.maxLength = 60; n.placeholder = "New category, for example Clients"; n.id = "cat-new-name";
    var col = el("input", "catcolor"); col.type = "color"; col.value = "#38bdf8"; col.id = "cat-new-color";
    var go = el("button", "btn", "Add category"); go.type = "submit";
    f.appendChild(labeled("Name of the new category", n, n.id)); f.appendChild(labeled("Colour of the new category", col, col.id)); f.appendChild(go);
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      n.removeAttribute("aria-invalid");
      if (!n.value.trim()) { say("Give it a name."); n.focus(); return; }
      change("/m/api/categories", { name: n.value, color: col.value }, "Category added.", n);
    });
    return f;
  }

  var drawn = null;
  function draw() {
    var keep = document.activeElement && document.activeElement.id;
    root.textContent = "";
    root.appendChild(status);
    var normals = D.filter(function (c) { return c.kind === "normal"; }).length, idx = 0;
    D.forEach(function (c) { root.appendChild(card(c, normals, c.kind === "normal" ? idx++ : 0)); });
    if (D.length < meta.max) root.appendChild(newForm());
    else root.appendChild(el("p", "hint show", "You have " + meta.max + " categories, the most there can be."));
    if (keep) { var k = document.getElementById(keep); if (k && k.focus) k.focus(); }
    drawn = true;
  }

  fetch("/m/api/categories", { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (r) { if (!r.ok) throw new Error("x"); return r.json(); })
    .then(function (j) { meta = j; D = j.categories; draw(); })
    .catch(function () { root.appendChild(el("p", "hint show", "Could not load your categories. Reload the page to try again.")); });
})();
