// The invite mail's link signs you in by itself: press the page's one button. It stays there if scripts are off.
(function () {
  var form = document.getElementById("welcome-auto");
  if (form) form.submit();
})();
