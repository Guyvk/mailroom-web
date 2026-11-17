(function () {
  var toggle = document.getElementById("theme-toggle");
  if (toggle) toggle.addEventListener("click", function () {
    var root = document.documentElement;
    var cur = root.getAttribute("data-theme") ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = cur === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("mr-theme", next); } catch (e) {}
  });

  var test = document.getElementById("test-btn");
  if (test) test.addEventListener("click", function () {
    var form = document.getElementById("mailbox-form");
    var out = document.getElementById("test-result");
    out.className = "hint"; out.textContent = "Testing...";
    fetch(test.dataset.url, { method: "POST", body: new FormData(form), credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (j) { out.textContent = j.message; out.className = j.ok ? "hint ok" : "hint error"; })
      .catch(function () { out.textContent = "Could not run the test."; out.className = "hint error"; });
  });

  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (!window.confirm(f.dataset.confirm)) e.preventDefault();
    });
  });
})();
