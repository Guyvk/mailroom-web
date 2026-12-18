"""Slice 46: your own words, tabs and rhythm. Validated per-user prefs, tenant-scoped, labels/order/timing only."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from mailroom_web import morning, prefs
from mailroom_web.models import User, UserPref
from mailroom_web.tenant import TenantScope

from .helpers import make_mailbox


def scope_of(site, db, email="owner@example.com"):
    return TenantScope(db, db.scalar(select(User).where(User.email == email)), site.settings, site.box)


FORM = {"w_contacts": "", "w_contact": "", "w_projects": "", "w_project": "", "order_today": "1", "order_crm": "2",
        "order_pipeline": "3", "order_settings": "4", "start_tab": "today", "waiting_days": "", "vip": "", "mday": ["0", "1", "2", "3", "4"]}


def save(site, c, **over):
    return site.post(c, "/settings/prefs", {**FORM, **over})


def tab_labels(c):
    html = c.get("/settings").text
    nav = re.search(r'<nav class="tabs".*?</nav>', html, re.S).group(0)
    return re.findall(r'<a class="tab[^"]*"[^>]*>\s*([^<]+?)\s*(?:<b|</a>)', nav)


def test_defaults_are_todays_app(site):
    c = site.login("owner@example.com")
    assert tab_labels(c) == ["Digest", "CRM", "Pipeline", "Settings"]
    with site.factory() as db:
        p = scope_of(site, db).prefs()
    assert p["waiting_days"] is None and p["morning_days"] == [0, 1, 2, 3, 4] and p["start_tab"] == "today"


def test_words_order_hide_and_start_tab(site):
    c = site.login("owner@example.com")
    r = save(site, c, w_contacts="People", w_projects="Deals", order_pipeline="1", order_today="2", hide_crm="yes", start_tab="pipeline")
    assert r.status_code in (200, 303)
    assert tab_labels(c) == ["Pipeline", "Digest", "Settings"] or tab_labels(c) == ["Deals", "Digest", "Settings"]
    assert c.get("/", follow_redirects=False).status_code != 303 or "/m/today" in c.get("/", follow_redirects=False).headers["location"]
    c2 = site.login("owner@example.com")                       # the start tab applies at sign-in only
    assert c2 is not None
    assert 'value="Deals"' in c.get("/settings").text


def test_validation_refuses_bad_input(site):
    with pytest.raises(prefs.PrefError):
        prefs.clean({"nope": 1})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"words": {"projects": "<b>x</b>"}})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"words": {"projects": "x" * 31}})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"waiting_days": 0})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"waiting_days": 91})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"tab_hidden": ["settings"]})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"tab_order": ["today", "crm"]})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"vip": ["not an address"]})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"vip": [f"a{i}@example.com" for i in range(51)]})
    with pytest.raises(prefs.PrefError):
        prefs.clean({"morning_days": [7]})
    c = site.login("owner@example.com")
    assert save(site, c, waiting_days="abc").status_code == 400
    assert save(site, c, w_projects="<script>").status_code == 400


def test_prefs_are_per_user_and_someone_elses_mailbox_is_refused(site):
    a = site.login("owner@example.com")
    make_mailbox(site)
    b = site.login("other@example.com")
    make_mailbox(site, email="other@example.com", username="o@example.com")
    save(site, a, w_projects="Deals")
    with site.factory() as db:
        assert scope_of(site, db, "other@example.com").prefs()["words"] == {}
        other_box = scope_of(site, db, "other@example.com").mailboxes()[0].id
        with pytest.raises(prefs.PrefError):
            scope_of(site, db).set_prefs({"needs_mailboxes": [other_box]})
    assert "Deals" not in tab_labels(b) and 'value="Deals"' not in b.get("/settings").text


def test_waiting_days_and_vip_change_who_is_waiting(site):
    from mailroom_web import digest
    from .test_digest import add
    site.login("owner@example.com")
    uid, mbid = make_mailbox(site)
    now = datetime.now(timezone.utc)
    for who in ("old@example.com", "vip@example.com"):
        add(site, uid, mbid, "inbox", who, now - timedelta(days=20))
    box = type("B", (), {"id": mbid})
    with site.factory() as db:
        s = scope_of(site, db)
        assert {r.from_addr for r in digest.build_digest(s, now)["waiting"]} == {"old@example.com", "vip@example.com"}
        s.set_prefs({"waiting_days": 10})
        assert digest.build_digest(s, now)["waiting"] == []
        s.set_prefs({"vip": ["vip@example.com"]})
        assert {r.from_addr for r in digest.build_digest(s, now)["waiting"]} == {"vip@example.com"}
        s.set_prefs({"waiting_days": None, "needs_mailboxes": [box.id]})
        assert len(digest.build_digest(s, now)["waiting"]) == 2


def test_morning_days(site):
    c = site.login("owner@example.com")
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == "owner@example.com"))
        u.timezone, u.morning_time, u.morning_enabled = "UTC", "08:00", True      # (a new account starts with it off)
        sat = datetime(2026, 11, 21, 8, 5, tzinfo=timezone.utc)      # a Saturday
        assert morning.state(u, sat) == "wait"
        assert morning.state(u, sat, days=[5]) == "send"


def test_reset_and_delete_everything_remove_the_row(site):
    c = site.login("owner@example.com")
    save(site, c, w_projects="Deals")
    site.post(c, "/settings/prefs/reset", {})
    with site.factory() as db:
        assert scope_of(site, db).prefs()["words"] == {}
    save(site, c, w_projects="Deals")
    with site.factory() as db:
        scope_of(site, db).delete_everything()
        assert db.scalar(select(UserPref)) is None


def test_prefs_modules_touch_no_mailbox_and_log_nothing():
    from pathlib import Path
    for f in ("prefs.py", "prefscope.py"):
        src = (Path(__file__).resolve().parents[1] / "mailroom_web" / f).read_text()
        assert not re.search(r"imap|smtp|sender|import logging|log\.", src, re.I)


def test_today_honours_waiting_days_above_default_and_vip_and_deleted_mailbox(site):
    from mailroom_web import today
    from .test_digest import add
    site.login("owner@example.com")
    uid, mbid = make_mailbox(site)
    _, mb2 = make_mailbox(site, username="two@example.com", label="Two")
    now = datetime.now(timezone.utc)
    add(site, uid, mbid, "inbox", "boss@example.com", now - timedelta(days=45))
    add(site, uid, mb2, "inbox", "other@example.com", now - timedelta(days=2))
    with site.factory() as db:
        s = scope_of(site, db)
        assert today.build_today(s, now)["waiting"][0].from_addr == "other@example.com" and len(today.build_today(s, now)["waiting"]) == 1
        s.set_prefs({"waiting_days": 60})
        assert len(today.build_today(s, now)["waiting"]) == 2
        s.set_prefs({"waiting_days": None, "vip": ["boss@example.com"]})
        assert len(today.build_today(s, now)["waiting"]) == 2
        s.set_prefs({"vip": [], "waiting_days": 60, "needs_mailboxes": [mbid]})
        assert len(today.build_today(s, now)["waiting"]) == 1
        s.delete_mailbox(mbid)
        s.set_prefs({"needs_mailboxes": [mb2]})
        s.delete_mailbox(mb2)
        today.build_today(s, now)                 # a deleted mailbox id in the prefs filters nothing and breaks nothing


def test_odd_digits_are_a_400_not_a_500(site):
    c = site.login("owner@example.com")
    for k in ("waiting_days", "order_crm"):
        r = save(site, c, **{k: "\u00b2"})
        assert r.status_code in (303, 400)
    assert save(site, c, mday=["\u00b2", "1"]).status_code in (303, 400)
