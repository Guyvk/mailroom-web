/* Digest view (carbon copy of the Mac page), step 38a: the frame and its data. */
(function () {
  "use strict";
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function lede(d) {
    var n = d.waiting.length;
    if (!d.mailboxes) return ["Add your first mailbox.", "Mailroom reads your mail and changes nothing in it."];
    if (n) return [n + (n === 1 ? " person is" : " people are") + " waiting on you.",
                   "Longest wait first. Reply, mark it done, or bring it back later."];
    return ["All clear.", "Nobody is waiting on you. The rest is below."];
  }
  function render(d) {
    var l = lede(d);
    document.getElementById("lede").textContent = l[0];
    document.getElementById("sub").textContent = l[1];
    var pills = document.getElementById("pills");
    pills.textContent = "";
    var need = el("button", "pill on");
    need.type = "button";
    need.appendChild(document.createTextNode("Needs you "));
    need.appendChild(el("b", "n", String(d.waiting.length)));
    pills.appendChild(need);
    d.piles.forEach(function (p) {
      var b = el("button", "pill");
      b.type = "button";
      b.appendChild(document.createTextNode(p.name + " "));
      b.appendChild(el("b", "n", String(p.count)));
      pills.appendChild(b);
    });
  }
  fetch("/m/api/digest", { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (r) { return r.json(); })
    .then(render)
    .catch(function () { document.getElementById("lede").textContent = "Could not load. Reload the page."; });
})();
