/* "+ Opp" on an opened message: the same steps as the Digest's + Opp (the Mac's trackOpp). An opp this message already
   belongs to opens (never a second one); the sender must already be a contact; then the Pipeline opens its New
   opportunity dialog for this message. Nothing is made until Add is pressed there. */
(function () {
  var b = document.getElementById("oppBtn");
  if (!b) return;
  var say = document.getElementById("oppSay");
  function tell(t) { if (say) say.textContent = t; }
  b.addEventListener("click", function () {
    var id = b.getAttribute("data-mid");
    b.disabled = true;
    fetch("/m/api/messages/" + encodeURIComponent(id) + "/opp-seed", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("http"); return r.json(); })
      .then(function (s) {
        if (s.opp_id) { window.location.href = "/m/pipeline?opp=" + s.opp_id; return; }
        if (!s.contact_id) {
          b.disabled = false;
          tell("Not in the CRM yet. " + (s.sender || "This sender") + " must be a contact first: press + CRM, then + Opp.");
          return;
        }
        window.location.href = "/m/pipeline?message=" + encodeURIComponent(id);
      })
      .catch(function () { b.disabled = false; tell("That did not work. Try again."); });
  });
})();
