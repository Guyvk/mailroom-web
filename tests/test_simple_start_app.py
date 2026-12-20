"""Simple start, builder 'app': b7 (what is copied from the owner's Mac is not shown to strangers). Invented data only."""
from datetime import timedelta

from sqlalchemy import select

from mailroom_web.models import Message, User, UserPref, utcnow
from mailroom_web.tenant import TenantScope

from .helpers import old_account


def scope_run(site, email, fn):
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == email))
        return fn(TenantScope(db, u, site.settings, site.box))


def _inbox_message(site, email):
    """A mailbox that can send, and one mail in it."""
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == email))
        scope = TenantScope(db, u, site.settings, site.box)
        mb = scope.create_mailbox(label="Main", imap_host="imap.example.com", imap_port=993, username="me@example.com",
                                  password="imap-pass-xyz", smtp_host="smtp.example.com", smtp_port=587)
        m = Message(user_id=u.id, mailbox_id=mb.id, direction="inbox", uid=1, thread_id="t1", from_addr="ann@example.org",
                    from_name="Ann", subject="Hello there", date=utcnow() - timedelta(days=1), preview="Hello")
        db.add(m)
        db.commit()
        return m.id


def _reply_info(site, c, mid):
    return c.get(f"/m/api/messages/{mid}").json()["reply"]


def _settings(c):
    return c.get("/settings").text


def _tag_meta(c):
    return c.get("/m/api/tags").json()


def test_a_new_account_starts_lean_and_an_older_one_does_not(site):
    site.login("new.test@gmail.com")
    old_account(site, "old.test@example.com")
    assert scope_run(site, "new.test@gmail.com", lambda s: s.start_lean()) is True
    assert scope_run(site, "old.test@example.com", lambda s: s.start_lean()) is False


def test_new_account_has_no_language_switch_until_it_sets_a_second_language(site):
    c = site.login("new.test@gmail.com")
    mid = _inbox_message(site, "new.test@gmail.com")
    assert _reply_info(site, c, mid)["switch"] is False
    assert 'name="second_language"' in _settings(c)
    r = site.post(c, "/settings/prefs", {"start_tab": "today", "second_language": "nl"})
    assert r.status_code == 303
    assert _reply_info(site, c, mid)["switch"] is True
    site.post(c, "/settings/prefs", {"start_tab": "today", "second_language": ""})
    assert _reply_info(site, c, mid)["switch"] is False


def test_the_script_shows_english_only_without_the_switch():
    import pathlib
    js = (pathlib.Path(__file__).parent.parent / "mailroom_web/static/m/digest.js").read_text()
    assert 'var twoLangs = info.switch !== false;' in js
    assert 'if (twoLangs) side.appendChild(flip);' in js
    assert '!twoLangs ? "en"' in js


def test_new_account_is_not_offered_the_macs_disciplines_or_connected_apps_until_it_uses_the_connector(site):
    c = site.login("new.test@gmail.com")
    assert _tag_meta(c)["mac_offer"] is False
    page = _settings(c)
    assert 'id="spp-apps"' in page and "Connected apps" in page         # 20 Dec 2026: always in the Settings list
    assert 'id="tagroot"' in page                                        # tags themselves stay
    # reachable on purpose: the Help link, and then it stays because a token exists
    assert 'id="spp-apps"' in c.get("/settings?apps=1").text
    assert 'href="/settings?apps=1"' in c.get("/help").text
    r = site.post(c, "/settings/tokens", {"name": "My Mac"})
    assert r.status_code in (200, 303), r.status_code
    assert _tag_meta(c)["mac_offer"] is True
    assert 'id="spp-apps"' in _settings(c)


def test_the_disciplines_offer_is_drawn_only_when_the_server_allows_it():
    import pathlib
    js = (pathlib.Path(__file__).parent.parent / "mailroom_web/static/m/tags.js").read_text()
    assert "if (meta.mac_offer === false) return null;" in js


def test_an_account_made_before_this_change_keeps_everything_and_its_rows_do_not_move(site):
    """Rule 32: no mark, no change, not even a stored byte."""
    c = old_account(site, "old.test@example.com")
    mid = _inbox_message(site, "old.test@example.com")
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == "old.test@example.com"))
        row = db.scalar(select(UserPref).where(UserPref.user_id == u.id))
        raw = row.data if row else None
    assert _reply_info(site, c, mid)["switch"] is True
    assert _tag_meta(c)["mac_offer"] is True
    page = _settings(c)
    assert 'id="spp-apps"' in page and "Connected apps" in page
    assert 'name="second_language"' not in page                             # nothing new to choose: it has the switch
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == "old.test@example.com"))
        row = db.scalar(select(UserPref).where(UserPref.user_id == u.id))
        assert (row.data if row else None) == raw
    assert "lean" not in (scope_run(site, "old.test@example.com", lambda s: s.prefs()).get("start") or {})


def test_an_account_that_had_the_start_mark_before_this_change_keeps_everything_too(site):
    """Made after #144 (it has `start.new`) but before this change (no `lean`): it saw the switch, so it keeps it."""
    c = site.login("mid.test@gmail.com")
    scope_run(site, "mid.test@gmail.com", lambda s: s.set_prefs({"start": {"new": True, "closed": False, "skipped": [], "morning": ""}}))
    mid = _inbox_message(site, "mid.test@gmail.com")
    assert scope_run(site, "mid.test@gmail.com", lambda s: s.start_lean()) is False
    assert _reply_info(site, c, mid)["switch"] is True
    assert _tag_meta(c)["mac_offer"] is True and 'id="spp-apps"' in _settings(c)


def test_resetting_settings_keeps_a_new_accounts_mark_so_nothing_comes_back_by_itself(site):
    c = site.login("new.test@gmail.com")
    site.post(c, "/settings/prefs/reset", {})
    assert scope_run(site, "new.test@gmail.com", lambda s: s.start_lean()) is True


def test_second_language_refuses_anything_but_none_or_dutch():
    import pytest
    from mailroom_web import prefs
    assert prefs.clean({"start_tab": "today", "second_language": "nl"})["second_language"] == "nl"
    with pytest.raises(prefs.PrefError):
        prefs.clean({"second_language": "fr"})
