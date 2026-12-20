/* The Mac's date wording in the user's own time zone (slice 63), mirroring mailroom_web/datefmt.py:
   "today 14:05", "yesterday", "Thu", "13 Nov", "13 Nov 2025". Display only: data attributes and APIs stay ISO.
   MrDates.fmt(value, withTime): value is an ISO datetime (an instant) or a plain "YYYY-MM-DD" day. */
(function () {
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  function zone() {
    var z = document.body && document.body.getAttribute("data-tz");
    if (!z) return undefined;
    try { new Intl.DateTimeFormat("en-GB", { timeZone: z }); return z; } catch (e) { return undefined; }
  }
  /* y, m (1-12), d, hh, mm of an instant in the zone (undefined = the browser's own). */
  function parts(date, tz) {
    var f = new Intl.DateTimeFormat("en-GB", { timeZone: tz, year: "numeric", month: "numeric", day: "numeric",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    var o = {};
    f.formatToParts(date).forEach(function (p) { o[p.type] = p.value; });
    return { y: +o.year, m: +o.month, d: +o.day, hh: o.hour, mm: o.minute };
  }
  function utcDay(y, m, d) { return Date.UTC(y, m - 1, d) / 86400000; }
  function word(y, m, d, ty, tm, td) {
    var delta = utcDay(ty, tm, td) - utcDay(y, m, d);
    if (delta === 0) return "today";
    if (delta === 1) return "yesterday";
    if (delta === -1) return "tomorrow";
    if (delta >= 2 && delta <= 6) return DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
    return d + " " + MONTHS[m - 1] + (y === ty ? "" : " " + y);
  }
  function fmt(value, withTime, now) {
    if (!value) return "";
    var tz = zone(), t = parts(now || new Date(), tz), s = String(value);
    var day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
    if (day) return word(+day[1], +day[2], +day[3], t.y, t.m, t.d);
    var dt = new Date(s);
    if (isNaN(dt.getTime())) return s;
    var p = parts(dt, tz), w = word(p.y, p.m, p.d, t.y, t.m, t.d);
    return w === "today" && withTime !== false ? w + " " + p.hh + ":" + p.mm : w;
  }
  /* A user who never saved a zone gets the browser's, remembered in a cookie so the server pages agree. */
  function remember() {
    try {
      var z = Intl.DateTimeFormat().resolvedOptions().timeZone;
      var m = /(^|; )mr_tz=([^;]*)/.exec(document.cookie);
      if (z && !document.body.getAttribute("data-tz-saved") && (!m || m[2] !== encodeURIComponent(z)))
        document.cookie = "mr_tz=" + encodeURIComponent(z) + "; path=/; max-age=31536000; SameSite=Lax";
    } catch (e) { /* no cookie, no zone: the page still reads right */ }
  }
  remember();
  /* Today's calendar day (YYYY-MM-DD) in the same zone. */
  function todayIso() {
    var p = parts(new Date(), zone());
    return p.y + "-" + ("0" + p.m).slice(-2) + "-" + ("0" + p.d).slice(-2);
  }
  /* The hour (0-23) now, in the same zone: a reminder comes back at 07:00, so today is still pickable before that. */
  function nowHour() { return parseInt(parts(new Date(), zone()).hh, 10); }
  function on(text) { return /^(today|tomorrow|yesterday)( |$)/.test(text) ? text : "on " + text; }
  /* "Tue 15 Dec 2026, 14:05" in the user's zone: the exact moment, shown next to the relative words. */
  function full(value) {
    var dt = new Date(String(value || ""));
    if (isNaN(dt.getTime())) return "";
    var p = parts(dt, zone());
    return DAYS[new Date(Date.UTC(p.y, p.m - 1, p.d)).getUTCDay()] + " " + p.d + " " + MONTHS[p.m - 1] + " " + p.y + ", " + p.hh + ":" + p.mm;
  }
  window.MrDates = { fmt: fmt, full: full, on: on, todayIso: todayIso, nowHour: nowHour };
})();
