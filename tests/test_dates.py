"""Slice 63: the Mac's date wording (today 14:05 / yesterday / Thu / 13 Nov / 13 Nov 2025) in the user's zone,
one helper for Python (datefmt.py, the `when`/`day` filters) with a JS mirror (static/dates.js)."""
import re
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import select

from mailroom_web import datefmt
from mailroom_web.models import User

from .test_contacts import seed

NOW = datetime(2026, 11, 20, 14, 30, tzinfo=timezone.utc)      # a Friday
RAW = re.compile(r"\b\d{4}-\d{2}-\d{2} \d{2}:\d{2}\b")
BARE = re.compile(r"(?<![\w-])\d{4}-\d{2}-\d{2}(?![\w-])")


def visible(html):
    """The text a person reads: no scripts, no tags (so no attributes), no comments."""
    html = re.sub(r"(?is)<(script|style)\b.*?</\1>|<!--.*?-->", " ", html)
    return re.sub(r"<[^>]+>", " ", html)


def at(y, m, d, hh=9, mm=5):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def test_today_shows_the_time_other_days_only_the_day():
    assert datefmt.fmt(at(2026, 11, 20, 14, 5), NOW) == "today 14:05"
    assert datefmt.fmt(at(2026, 11, 19, 23, 59), NOW) == "yesterday"
    assert datefmt.fmt(at(2026, 11, 17), NOW) == "Tue"                 # past, within six days: the weekday
    assert datefmt.fmt(at(2026, 11, 14), NOW) == "Sat"
    assert datefmt.fmt(at(2026, 11, 13), NOW) == "13 Nov"              # a week back: day and month
    assert datefmt.fmt(at(2025, 11, 13), NOW) == "13 Nov 2025"         # another year
    assert datefmt.fmt(at(2026, 1, 2), NOW) == "2 Jan"
    assert datefmt.fmt(None, NOW) == ""


def test_the_users_time_zone_decides_the_day():
    late = at(2026, 11, 19, 23, 30)
    assert datefmt.fmt(late, NOW, "UTC") == "yesterday"
    assert datefmt.fmt(late, NOW, "Europe/Amsterdam") == "today 00:30"   # already after midnight there
    assert datefmt.fmt(late, NOW, "Not/AZone") == "yesterday"             # unknown zone falls back to UTC


def test_plain_dates_and_naive_values():
    assert datefmt.fmt(date(2026, 11, 20), NOW) == "today"
    assert datefmt.fmt(date(2026, 11, 21), NOW) == "tomorrow"           # a future day never reads like a past weekday
    assert datefmt.fmt(date(2026, 11, 25), NOW) == "25 Nov"
    assert datefmt.fmt("2026-11-25", NOW) == "25 Nov" and datefmt.fmt("2026-11-20", NOW) == "today"
    assert datefmt.fmt("not a date", NOW) == "not a date"
    assert datefmt.fmt(date(2027, 3, 1), NOW) == "1 Mar 2027"
    assert datefmt.fmt(datetime(2026, 11, 20, 8, 0), NOW) == "today 08:00"   # naive means UTC
    assert datefmt.fmt(at(2026, 11, 20, 8, 0), NOW, with_time=False) == "today"


def test_key_pages_show_no_raw_timestamps(site):
    c = site.login("owner@example.com")
    seed(site)
    with site.factory() as db:
        db.scalar(select(User).where(User.email == "owner@example.com")).timezone = "Europe/Amsterdam"
        db.commit()
    for url in ("/", "/m/today", "/m/crm", "/m/pipeline", "/contacts", "/projects", "/settings", "/start", "/settings?page=data"):
        r = c.get(url)
        assert r.status_code == 200, url
        assert not RAW.search(r.text), url
        assert not BARE.search(visible(r.text)), (url, BARE.search(visible(r.text)))
        if url.startswith("/m/"):
            assert 'data-tz="Europe/Amsterdam"' in r.text


def test_the_js_mirror_is_shipped_and_used():
    root = Path(__file__).resolve().parents[1] / "mailroom_web"
    js = (root / "static" / "dates.js").read_text()
    assert "yesterday" in js and "MrDates" in js
    assert "MrDates" in (root / "static" / "m" / "digest.js").read_text()
    assert "dates.js" in (root / "templates" / "m" / "base.html").read_text()


def test_calendar_days_and_due_dates_read_in_words_on_the_pages(site):
    from .test_boards import new_card
    c = site.login("owner@example.com")
    seed(site)
    card = new_card(site, c, "Follow up")
    from .test_contacts import scope
    with site.factory() as db:
        scope(site, db).update_project(card["id"], {"due": "2030-05-17", "next_step": "Call"})
    assert "17 May 2030" in c.get("/projects").text
    assert not BARE.search(visible(c.get("/projects").text))
    with site.factory() as db:
        from .test_contacts import scope
        s = scope(site, db)
        s.set_project_archived(card["id"], True)
    assert not BARE.search(visible(c.get("/settings").text))


def test_user_without_a_saved_zone_gets_the_browser_zone_from_a_cookie(site):
    c = site.login("owner@example.com")
    assert 'data-tz=""' in c.get("/m/crm").text                 # never saved: the script uses the browser's zone
    c.cookies.set("mr_tz", "Europe/Lisbon")
    assert 'data-tz="Europe/Lisbon"' in c.get("/m/crm").text
    c.cookies.set("mr_tz", "Not/AZone")
    assert 'data-tz=""' in c.get("/m/crm").text
    with site.factory() as db:
        db.scalar(select(User).where(User.email == "owner@example.com")).timezone = "Europe/Amsterdam"
        db.commit()
    assert 'data-tz="Europe/Amsterdam"' in c.get("/m/crm").text    # a saved zone always wins


def test_on_wording_and_raw_text_kept():
    from mailroom_web import datefmt
    assert datefmt.on("tomorrow") == "tomorrow"
    assert datefmt.on("today 14:05") == "today 14:05"
    assert datefmt.on("13 Nov") == "on 13 Nov"
    assert datefmt.fmt("soon-ish text", datetime(2026, 11, 20, tzinfo=timezone.utc)) == "soon-ish text"


def test_later_choices_follow_the_local_calendar_day():
    from datetime import datetime, timezone
    from mailroom_web import today
    now = datetime(2026, 11, 20, 23, 30, tzinfo=timezone.utc)      # already Saturday 21 Nov in Sydney
    syd = today.later_dates(now, "Australia/Sydney")
    assert syd["tomorrow"].date().isoformat() == "2026-11-22"
    assert today.later_dates(now, "UTC")["tomorrow"].date().isoformat() == "2026-11-21"
    assert today.later_dates(now, "UTC")["nextweek"].date().isoformat() == "2026-11-23"


def test_encoded_zone_cookie_is_understood_and_saved_zone_is_marked(site):
    c = site.login("owner@example.com")
    c.cookies.set("mr_tz", "Europe%2FLisbon")                   # what dates.js writes
    page = c.get("/m/crm").text
    assert 'data-tz="Europe/Lisbon"' in page and 'data-tz-saved=""' in page


def test_later_in_the_evening_west_of_utc_still_sleeps():
    from datetime import datetime, timezone
    from mailroom_web import today
    now = datetime(2026, 11, 21, 4, 0, tzinfo=timezone.utc)     # Friday 20:00 in Los Angeles
    when = today.later_dates(now, "America/Los_Angeles")["tomorrow"]
    from mailroom_web.datefmt import zone
    assert when.date() > now.astimezone(zone("America/Los_Angeles")).date()   # build_today compares calendar days


def test_full_date_and_time_in_the_users_zone():
    from datetime import datetime, timezone
    from mailroom_web import datefmt
    t = datetime(2026, 12, 15, 13, 5, tzinfo=timezone.utc)
    assert datefmt.full(t, "UTC") == "Tue 15 Dec 2026, 13:05"
    assert datefmt.full(t, "Europe/Amsterdam") == "Tue 15 Dec 2026, 14:05"
    assert datefmt.full(None, "UTC") == ""
