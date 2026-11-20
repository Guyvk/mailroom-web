/* "Let's stay in contact": shows the number as it will be saved (same rules as intake.py clean_phone). */
(function () {
  var form = document.getElementById("intake-form");
  if (!form) return;
  var dial = {};
  (form.getAttribute("data-dial") || "").split(",").forEach(function (p) { var kv = p.split("="); dial[kv[0]] = kv[1]; });
  var phone = document.getElementById("phone"), country = document.getElementById("country");
  var out = document.getElementById("phone-saved"), date = document.getElementById("when_date");
  function saved() {
    var raw = phone.value.normalize("NFKC").trim();
    if (!/[0-9]/.test(raw) || /[^\x00-\x7f]/.test(raw.replace(/[\u2010-\u2015]/g, "-"))) { out.textContent = ""; return; }
    if (/^\s*(\+|00)/.test(raw)) raw = raw.replace(/\(\s*0\s*\)/g, "");
    var digits = raw.replace(/[^0-9]/g, ""), compact = raw.replace(/[\s().\u2010-\u2015-]/g, ""), n;
    if (compact.charAt(0) === "+") n = digits;
    else if (compact.indexOf("00") === 0) n = digits.slice(2);
    else n = dial[country.value] + (country.value === "IT" ? digits : digits.replace(/^0+/, ""));
    out.textContent = n.length >= 8 && n.length <= 15 && n.charAt(0) !== "0" ? "Saved as +" + n : "";
  }
  phone.addEventListener("input", saved);
  country.addEventListener("change", saved);
  date.addEventListener("input", function () {
    if (date.value) document.getElementById("when-none").checked = true;
  });
  saved();
})();
