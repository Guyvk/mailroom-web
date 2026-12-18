/* Settings > Disciplines and tags, and Settings > Contact fields (slice 44). Built with textContent only (CSP: no
   inline script or style, no HTML strings). Each field saves on its own and an undo covers only that change; when a
   save fails the typed text stays in the box and the reason is shown next to it. */
(function () {
  "use strict";
  var tagRoot = document.getElementById("tagroot"), fieldRoot = document.getElementById("fieldroot");
  if (!tagRoot && !fieldRoot) return;
  var csrf = document.body.getAttribute("data-csrf") || "";
  var D = null, meta = null, busy = false, queue = [];
  function next() { var f = queue.shift(); if (f) f(); }
  var tagStatus = document.createElement("div"), fieldStatus = document.createElement("div");
  [tagStatus, fieldStatus].forEach(function (s) { s.className = "catstatus"; s.setAttribute("role", "status"); });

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
        if (!r.ok && !j.error) j.error = typeof j.detail === "string" ? j.detail : "That did not work (" + r.status + ").";
        j.ok = r.ok && j.ok !== false;
        return j;
      });
    });
  }
  function say(status, text, undo) {
    status.textContent = "";
    status.appendChild(document.createTextNode(text + " "));
    if (undo && !(undo instanceof Array && !undo.length)) {
      var u = el("button", "fixb", "Undo"); u.type = "button";
      u.addEventListener("click", function () {
        var urls = [].concat(undo).reverse(), last = null;      /* an offer made several tags: take them back newest first */
        urls.reduce(function (p, url) {
          return p.then(function (ok) { return ok === false ? false : api(url).then(function (x) { last = x; return x.ok; }); });
        }, Promise.resolve(true)).then(function (ok) {
          if (ok && last) { D = { tags: last.tags, fields: last.fields }; draw(); say(status, "Undone."); }
          else say(status, (last && last.error) || "Could not undo that.");
        }).catch(function () { say(status, "Could not undo that. Nothing was changed."); });
      });
      status.appendChild(u);
    }
  }
  /* One change: send it, then redraw from the server's answer. On failure nothing is redrawn, so drafts stay. */
  function change(status, url, data, said, field) {
    if (busy) {                                   /* a request is in flight: run this one right after it */
      return new Promise(function (resolve) { queue.push(function () { resolve(change(status, url, data, said, field)); }); });
    }
    busy = true;
    return api(url, data).then(function (x) {
      busy = false; next();
      if (x.ok) { D = { tags: x.tags, fields: x.fields }; draw(); say(status, said, x.undo); return x; }
      if (field) { field.setAttribute("aria-invalid", "true"); field.title = x.error || ""; }
      say(status, x.error || "That did not work. Nothing was changed.");
    }).catch(function () {
      busy = false; next();
      if (field) field.setAttribute("aria-invalid", "true");
      say(status, "That did not work. Your text is still here; nothing was changed.");
    });
  }
  function labeled(text, node, id) {
    node.id = id;
    var l = el("label", "sr", text); l.setAttribute("for", id);
    var w = document.createElement("span"); w.appendChild(l); w.appendChild(node);
    return w;
  }
  function textInput(value, max, label, id, onSave, cls) {
    var i = el("input", "catin " + (cls || "")); i.type = "text"; i.maxLength = max; i.value = value;
    i.addEventListener("change", function () { i.removeAttribute("aria-invalid"); onSave(i.value, i); });
    return labeled(label, i, id);
  }
  function moveButtons(tools, base, id, name, idx, n, status) {
    var up = el("button", "fixb", "Up"), dn = el("button", "fixb", "Down");
    up.type = dn.type = "button";
    up.disabled = idx === 0; dn.disabled = idx === n - 1;
    up.setAttribute("aria-label", "Move " + name + " up"); dn.setAttribute("aria-label", "Move " + name + " down");
    up.addEventListener("click", function () { change(status, base + id + "/move", { direction: "up" }, "Moved up."); });
    dn.addEventListener("click", function () { change(status, base + id + "/move", { direction: "down" }, "Moved down."); });
    tools.appendChild(up); tools.appendChild(dn);
  }

  /* ---- tags ---- */
  function tagCard(t, idx) {
    var box = el("div", "catcard tagcard");
    var head = el("div", "cathead");
    var sw = el("input", "catcolor"); sw.type = "color"; sw.value = t.color;
    sw.addEventListener("change", function () { change(tagStatus, "/m/api/tags/" + t.id, { color: sw.value }, "Colour saved.", sw); });
    head.appendChild(labeled("Colour of " + t.name, sw, "tag-color-" + t.id));
    head.appendChild(textInput(t.name, 40, "Name", "tag-name-" + t.id, function (v, i) {
      change(tagStatus, "/m/api/tags/" + t.id, { name: v }, "Renamed. Every contact with this tag now shows the new name.", i);
    }, "name"));
    head.appendChild(el("span", "hint show", t.count + (t.count === 1 ? " contact" : " contacts")));
    var tools = el("span", "cattools");
    moveButtons(tools, "/m/api/tags/", t.id, t.name, idx, D.tags.length, tagStatus);
    if (D.tags.length > 1) {
      var sel = el("select", "catin"); sel.id = "tag-merge-" + t.id;
      var first = el("option", "", "Merge into…"); first.value = ""; sel.appendChild(first);
      D.tags.forEach(function (o) { if (o.id !== t.id) { var op = el("option", "", o.name); op.value = String(o.id); sel.appendChild(op); } });
      sel.addEventListener("change", function () {
        if (!sel.value) return;
        var into = D.tags.filter(function (o) { return String(o.id) === sel.value; })[0];
        change(tagStatus, "/m/api/tags/" + t.id + "/merge", { into: sel.value }, "“" + t.name + "” merged into “" + (into ? into.name : "") + "”.", sel);
      });
      tools.appendChild(labeled("Merge " + t.name + " into another tag", sel, sel.id));
    }
    var del = el("button", "fixb", "Delete"); del.type = "button";
    del.setAttribute("aria-label", "Delete " + t.name);
    del.addEventListener("click", function () {
      change(tagStatus, "/m/api/tags/" + t.id + "/delete", {}, "“" + t.name + "” deleted and taken off " + t.count + (t.count === 1 ? " contact." : " contacts."));
    });
    tools.appendChild(del);
    head.appendChild(tools);
    box.appendChild(head);
    return box;
  }
  /* The Mac's five disciplines, offered (never applied) to an account that does not have them: one press adds the
     ones that are missing, beside what is there. Nothing that exists is renamed, recoloured or moved. */
  var MAC_FIVE = ["music", "pr", "pr_co", "web3", "regen"];
  function macOffer() {
    var have = {};
    D.tags.forEach(function (t) { have[t.name.toLowerCase()] = true; });
    if (meta.mac_offer === false) return null;      /* simple start b7: only for accounts that use the Mac connector, or had them */
    var missing = MAC_FIVE.filter(function (n) { return !have[n]; });
    if (!missing.length || D.tags.length + missing.length > meta.max_tags) return null;
    var box = el("div", "catnewrow macoffer");
    var b = el("button", "btn", "Add the Mac\u2019s five disciplines");
    b.type = "button"; b.id = "tag-mac-five";
    b.title = "Adds " + missing.join(", ") + " to your list. Your own tags stay exactly as they are.";
    b.addEventListener("click", function () {
      var undos = [], done = [];
      missing.reduce(function (p, name) {
        return p.then(function () { return change(tagStatus, "/m/api/tags", { name: name }, "", null).then(function (x) { if (x && x.ok) { undos.push(x.undo); done.push(name); } }); });
      }, Promise.resolve()).then(function () {
        say(tagStatus, done.length ? "Added " + done.join(", ") + "." : "Nothing was added.", undos);
      });
    });
    box.appendChild(b);
    box.appendChild(el("span", "hint show", "Adds " + missing.join(", ") + ". Yours stay as they are."));
    return box;
  }
  function tagNew() {
    var f = el("form", "catnewrow");
    var n = el("input", "catin"); n.type = "text"; n.maxLength = 40; n.placeholder = "New tag, for example Press"; n.id = "tag-new-name";
    var col = el("input", "catcolor"); col.type = "color"; col.value = "#38bdf8"; col.id = "tag-new-color";
    var go = el("button", "btn", "Add tag"); go.type = "submit";
    f.appendChild(labeled("Name of the new tag", n, n.id)); f.appendChild(labeled("Colour of the new tag", col, col.id)); f.appendChild(go);
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      n.removeAttribute("aria-invalid");
      if (!n.value.trim()) { say(tagStatus, "Give it a name."); n.focus(); return; }
      change(tagStatus, "/m/api/tags", { name: n.value, color: col.value }, "Tag added.", n);
    });
    return f;
  }

  /* ---- contact fields ---- */
  function fieldCard(f, idx) {
    var box = el("div", "catcard fieldcard");
    var head = el("div", "cathead");
    head.appendChild(textInput(f.label, 40, "Label", "fld-label-" + f.id, function (v, i) {
      change(fieldStatus, "/m/api/contact-fields/" + f.id, { label: v }, "Saved.", i);
    }, "name"));
    var typeName = (meta.types.filter(function (t) { return t.type === f.type; })[0] || { label: f.type }).label;
    head.appendChild(el("span", "hint show", typeName));
    var tools = el("span", "cattools");
    moveButtons(tools, "/m/api/contact-fields/", f.id, f.label, idx, D.fields.length, fieldStatus);
    var col = el("input"); col.type = "checkbox"; col.checked = f.column; col.id = "fld-col-" + f.id;
    col.addEventListener("change", function () {
      change(fieldStatus, "/m/api/contact-fields/" + f.id, { column: col.checked ? "yes" : "no" },
        col.checked ? "Shown as a column in Contacts." : "No longer a column in Contacts.");
    });
    var cl = el("label", "cathide", " Column in Contacts"); cl.setAttribute("for", col.id); cl.insertBefore(col, cl.firstChild);
    tools.appendChild(cl);
    var del = el("button", "fixb", "Delete"); del.type = "button";
    del.setAttribute("aria-label", "Delete " + f.label);
    del.addEventListener("click", function () { change(fieldStatus, "/m/api/contact-fields/" + f.id + "/delete", {}, "“" + f.label + "” deleted, with what contacts had in it."); });
    tools.appendChild(del);
    head.appendChild(tools);
    box.appendChild(head);
    if (f.type === "choice") {
      box.appendChild(textInput(f.choices.join(", "), 800, "Choices, separated by commas", "fld-choices-" + f.id, function (v, i) {
        change(fieldStatus, "/m/api/contact-fields/" + f.id, { choices: v }, "Choices saved.", i);
      }, "note"));
    }
    return box;
  }
  function fieldNew() {
    var f = el("form", "catnewrow");
    var n = el("input", "catin"); n.type = "text"; n.maxLength = 40; n.placeholder = "New field, for example Birthday"; n.id = "fld-new-label";
    var ty = el("select", "catin"); ty.id = "fld-new-type";
    meta.types.forEach(function (t) { var op = el("option", "", t.label); op.value = t.type; ty.appendChild(op); });
    var ch = el("input", "catin"); ch.type = "text"; ch.maxLength = 800; ch.placeholder = "Choices, separated by commas"; ch.id = "fld-new-choices"; ch.hidden = true;
    ty.addEventListener("change", function () { ch.hidden = ty.value !== "choice"; });
    var go = el("button", "btn", "Add field"); go.type = "submit";
    f.appendChild(labeled("Label of the new field", n, n.id)); f.appendChild(labeled("Kind of field", ty, ty.id));
    f.appendChild(labeled("Choices", ch, ch.id)); f.appendChild(go);
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      n.removeAttribute("aria-invalid");
      if (!n.value.trim()) { say(fieldStatus, "Give it a label."); n.focus(); return; }
      change(fieldStatus, "/m/api/contact-fields", { label: n.value, type: ty.value, choices: ch.value }, "Field added.", n);
    });
    return f;
  }

  /* Unsubmitted typing in the "new" boxes survives a redraw. */
  var DRAFTS = ["tag-new-name", "tag-new-color", "fld-new-label", "fld-new-type", "fld-new-choices"];
  function saveDrafts() {
    var o = {};
    DRAFTS.forEach(function (id) { var e = document.getElementById(id); if (e) o[id] = e.value; });
    return o;
  }
  function restoreDrafts(o) {
    DRAFTS.forEach(function (id) {
      var e = document.getElementById(id);
      if (e && o[id] !== undefined) e.value = o[id];
    });
    var ty = document.getElementById("fld-new-type"), ch = document.getElementById("fld-new-choices");
    if (ty && ch) ch.hidden = ty.value !== "choice";
  }
  function draw() {
    var keep = document.activeElement && document.activeElement.id, drafts = saveDrafts();
    if (tagRoot) {
      tagRoot.textContent = "";
      tagRoot.appendChild(tagStatus);
      D.tags.forEach(function (t, i) { tagRoot.appendChild(tagCard(t, i)); });
      if (!D.tags.length) tagRoot.appendChild(el("p", "hint show", "No tags yet. Make one below, or type one on a contact card."));
      var offer = macOffer();
      if (offer) tagRoot.appendChild(offer);
      if (D.tags.length < meta.max_tags) tagRoot.appendChild(tagNew());
      else tagRoot.appendChild(el("p", "hint show", "You have " + meta.max_tags + " tags, the most there can be."));
    }
    if (fieldRoot) {
      fieldRoot.textContent = "";
      fieldRoot.appendChild(fieldStatus);
      D.fields.forEach(function (f, i) { fieldRoot.appendChild(fieldCard(f, i)); });
      if (!D.fields.length) fieldRoot.appendChild(el("p", "hint show", "No extra fields yet."));
      if (D.fields.length < meta.max_fields) fieldRoot.appendChild(fieldNew());
      else fieldRoot.appendChild(el("p", "hint show", "You have " + meta.max_fields + " fields, the most there can be."));
    }
    restoreDrafts(drafts);
    if (keep) { var k = document.getElementById(keep); if (k && k.focus) k.focus(); }
  }

  fetch("/m/api/tags", { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (r) { if (!r.ok) throw new Error("x"); return r.json(); })
    .then(function (j) { meta = j; D = { tags: j.tags, fields: j.fields }; draw(); })
    .catch(function () {
      [tagRoot, fieldRoot].forEach(function (r) { if (r) r.appendChild(el("p", "hint show", "Could not load this. Reload the page to try again.")); });
    });
})();
