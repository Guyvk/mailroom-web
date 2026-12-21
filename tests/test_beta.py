"""Slice 24: feedback button, beta invite, check-in mails, beta measures on /admin."""
import re
from datetime import timedelta

from sqlalchemy import func, select

from mailroom_web import beta, payments
from mailroom_web.models import Feedback, InviteCode, User, utcnow

from .conftest import Site

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


def site_():
    return Site(admin_emails=("boss@example.com",), support_email="support@example.com")


def test_feedback_button_is_on_every_signed_in_screen_and_knows_where_you_came_from():
    s = site_()
    c = s.login("a@example.com")
    for path in ("/", "/mailboxes/new", "/settings", "/help", "/data/changes"):    # /mailboxes and /data now open the Settings popup
        page = c.get(path).text
        assert 'class="feedback-fab"' in page and f"from={path}" in page, path
    assert 'class="feedback-fab"' not in s.client().get("/login").text      # nobody signed in


def test_feedback_saved_per_user_and_mailed_once_to_support():
    s = site_()
    c = s.login("a@example.com")
    s.mailer.outbox.clear()
    r = s.post(c, "/feedback", {"text": "The Later button hid my row", "screen": "/messages/5", "attach": "yes"},
               files={"shot": ("s.png", PNG, "image/png")})
    assert r.status_code == 200 and "Thank you" in r.text
    with s.factory() as db:
        f = db.scalars(select(Feedback)).one()
        assert f.screen == "/messages/5" and f.shot == PNG and f.shot_type == "image/png"
        assert f.user_id == db.scalar(select(User.id).where(User.email == "a@example.com"))
    assert [m["to"] for m in s.mailer.outbox] == ["support@example.com"]
    assert "Later button" in s.mailer.outbox[0]["body"] and "/messages/5" in s.mailer.outbox[0]["body"]


def test_feedback_validates_text_screen_and_picture():
    s = site_()
    c = s.login("a@example.com")
    assert s.post(c, "/feedback", {"text": "  "}).status_code == 400
    assert s.post(c, "/feedback", {"text": "x" * 2001}).status_code == 400
    r = s.post(c, "/feedback", {"text": "hi", "attach": "yes"}, files={"shot": ("s.png", b"not a picture", "image/png")})
    assert r.status_code == 400
    r = s.post(c, "/feedback", {"text": "hi", "attach": "yes"}, files={"shot": ("s.png", PNG + b"0" * 1_000_001, "image/png")})
    assert r.status_code == 400
    r = s.post(c, "/feedback", {"text": "hi", "screen": "//evil.example/x"})
    assert r.status_code == 200
    with s.factory() as db:
        assert db.scalars(select(Feedback)).one().screen == ""


def test_feedback_is_limited_per_day_and_needs_csrf_and_login():
    s = site_()
    c = s.login("a@example.com")
    for _ in range(10):
        assert s.post(c, "/feedback", {"text": "note"}).status_code == 200
    assert s.post(c, "/feedback", {"text": "note"}).status_code == 429
    assert c.post("/feedback", data={"text": "x"}).status_code == 403
    assert s.client().get("/feedback").status_code == 303


def test_admin_lists_feedback_and_screenshot_only_for_admins():
    s = site_()
    c = s.login("a@example.com")
    s.post(c, "/feedback", {"text": "FEEDBACK-TEXT-1", "screen": "/", "attach": "yes"}, files={"shot": ("s.png", PNG, "image/png")})
    boss = s.login("boss@example.com")
    page = boss.get("/admin").text
    # slice 67: the note went to the support address; the admin page lists it without its (sealed) text
    assert "FEEDBACK-TEXT-1" not in page and "screenshot" in page
    with s.factory() as db:
        fid = db.scalar(select(Feedback.id))
    shot = boss.get(f"/admin/feedback/{fid}/screenshot")
    assert shot.status_code == 200 and shot.content == PNG and shot.headers["content-type"] == "image/png"
    assert c.get(f"/admin/feedback/{fid}/screenshot").status_code == 404
    assert s.client().get(f"/admin/feedback/{fid}/screenshot").status_code == 404
    assert c.get("/admin").status_code == 404


def test_feedback_is_deleted_with_the_account():
    s = site_()
    c = s.login("a@example.com")
    s.post(c, "/feedback", {"text": "bye"}, files={"shot": ("s.png", PNG, "image/png")})
    s.post(c, "/data/delete", {"confirm": "Delete"})
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(Feedback)) == 0


def test_admin_sends_a_beta_invite_with_a_working_code():
    s = site_()
    boss = s.login("boss@example.com")
    s.mailer.outbox.clear()
    r = s.post(boss, "/admin/beta-invite", {"email": "friend@example.com"})
    assert r.status_code == 303
    [m] = s.mailer.outbox
    assert m["to"] == "friend@example.com" and "/auth/welcome?token=" in m["body"]
    code = re.search(r"start key: (\S+)", m["body"]).group(1)
    with s.factory() as db:
        friend = User(email="friend@example.com")
        db.add(friend)
        db.commit()
        assert payments.redeem(db, friend, code) is True
        assert db.scalar(select(InviteCode.invited_email_hash).where(InviteCode.used_by_user_id == friend.id))
    plain = s.login("nobody@example.com")
    assert s.post(plain, "/admin/beta-invite", {"email": "x@example.com"}).status_code == 404
    assert s.post(boss, "/admin/beta-invite", {"email": "not-an-email"}).status_code == 400


def _beta_user(s, email, used_days_ago):
    with s.factory() as db:
        u = User(email=email)
        db.add(u)
        db.commit()
        (code,) = payments.new_invite_codes(db, 1)
        assert payments.redeem(db, u, code)
        row = db.scalar(select(InviteCode).where(InviteCode.used_by_user_id == u.id))
        row.used_at = utcnow() - timedelta(days=used_days_ago)
        db.commit()
        return u.id


def _run(s, now=None):
    return beta.send_checkins(s.factory, s.settings, s.mailer, now or utcnow())


def test_checkins_go_out_on_day_7_and_day_21_once_each_with_one_question_and_opt_out():
    s = site_()
    uid = _beta_user(s, "b@example.com", used_days_ago=7)
    s.mailer.outbox.clear()
    assert _run(s) == 1 and _run(s) == 0                      # never repeated
    [m] = s.mailer.outbox
    assert m["to"] == "b@example.com" and "after a week" in m["subject"] and "/checkin/stop" in m["body"]
    assert m["body"].split("Stop these check-in mails")[0].count("?") == 1
    now = utcnow() + timedelta(days=14)
    assert _run(s, now) == 1 and _run(s, now) == 0
    assert "three weeks" in s.mailer.outbox[-1]["subject"]


def test_checkins_skip_young_demo_locked_and_stale_cases():
    s = site_()
    _beta_user(s, "young@example.com", 3)
    _beta_user(s, "late@example.com", 22)                     # day 7 is long gone: only the day-21 question
    s.mailer.outbox.clear()
    _run(s)
    assert [m["to"] for m in s.mailer.outbox] == ["late@example.com"]      # only the day-21 one
    assert "three weeks" in s.mailer.outbox[0]["subject"]
    with s.factory() as db:
        assert db.scalar(select(User.checkin7_sent).where(User.email == "late@example.com")) is True


def test_checkin_opt_out_link_works_by_post_and_stops_the_mails():
    s = site_()
    uid = _beta_user(s, "b@example.com", 8)
    url = beta.optout_url(s.settings, uid)
    path = url.replace("http://testserver", "")
    c = s.client()
    page = c.get(path)
    assert page.status_code == 200
    with s.factory() as db:
        assert db.scalar(select(User.checkin_optout).where(User.id == uid)) is False   # GET changes nothing
    q = re.search(r"u=(\d+)&t=(\w+)", path)
    assert s.post(c, "/checkin/stop", {"u": q.group(1), "t": q.group(2)}).status_code == 200
    s.mailer.outbox.clear()
    assert _run(s) == 0 and s.mailer.outbox == []
    assert c.get(f"/checkin/stop?u={uid}&t=bad").status_code == 400
    assert s.post(c, "/checkin/stop", {"u": str(uid), "t": "bad"}).status_code == 400


def test_checkins_never_go_to_people_without_an_invite_code():
    s = site_()
    s.login("plain@example.com")
    s.mailer.outbox.clear()
    assert _run(s, utcnow() + timedelta(days=8)) == 0


def test_admin_shows_beta_marker_and_measures_without_content():
    s = site_()
    _beta_user(s, "b@example.com", 1)
    boss = s.login("boss@example.com")
    page = boss.get("/admin").text
    assert "<th>Beta</th>" in page and ">yes<" in page and "b@example.com" not in page


def test_no_feedback_text_or_screenshot_in_logs(caplog):
    s = site_()
    c = s.login("a@example.com")
    with caplog.at_level("DEBUG"):
        s.post(c, "/feedback", {"text": "SECRET-FEEDBACK-WORDS"}, files={"shot": ("s.png", PNG, "image/png")})
    assert "SECRET-FEEDBACK-WORDS" not in caplog.text


def test_feedback_cap_is_checked_after_insert_and_uses_the_constant(monkeypatch):
    s = site_()
    monkeypatch.setattr(beta, "FEEDBACK_PER_DAY", 2)
    c = s.login("a@example.com")
    assert [s.post(c, "/feedback", {"text": "n"}).status_code for _ in range(3)] == [200, 200, 429]
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(Feedback)) == 2


def test_a_huge_upload_is_refused_before_it_is_read():
    s = site_()
    c = s.login("a@example.com")
    r = s.post(c, "/feedback", {"text": "x"}, files={"shot": ("s.png", PNG + b"0" * 1_400_000, "image/png")})
    assert r.status_code == 413
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(Feedback)) == 0


def test_failed_invite_mail_leaves_no_live_code():
    s = site_()
    boss = s.login("boss@example.com")

    def boom(*a, **k):
        raise OSError("smtp down")
    s.mailer.send = boom
    assert s.post(boss, "/admin/beta-invite", {"email": "f@example.com"}).status_code == 503
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(InviteCode)) == 0


def test_dev_console_mailer_never_prints_feedback_or_invites(caplog):
    from mailroom_web.mailer import ConsoleMailer
    c2 = Site(admin_emails=("boss@example.com",), mail_backend="console")
    from mailroom_web.app import create_app
    app = create_app(c2.settings, mailer=ConsoleMailer())
    from fastapi.testclient import TestClient
    from mailroom_web.security import csrf_token_for
    from .conftest import SECRET
    cl = TestClient(app, base_url=c2.settings.base_url, follow_redirects=False)
    cl.get("/login")
    from mailroom_web import auth
    with app.state.session_factory() as db:
        u = auth.User(email="a@example.com")
        db.add(u)
        db.commit()
        cl.cookies.set(auth.SESSION_COOKIE, auth.start_session(db, c2.settings, u))
    tok = csrf_token_for(SECRET, cl.cookies.get("mr_csrf"))
    with caplog.at_level("DEBUG"):
        r = cl.post("/feedback", data={"text": "PRIVATE-WORDS", "csrf_token": tok})
    assert r.status_code == 200 and "PRIVATE-WORDS" not in caplog.text


def test_feedback_is_in_the_export_zip():
    import io
    import zipfile
    s = site_()
    c = s.login("a@example.com")
    s.post(c, "/feedback", {"text": "EXPORT-ME", "screen": "/"})
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    assert "EXPORT-ME" in z.read("feedback.csv").decode()


# --- the public waitlist door is OFF by default since sales opened (21 Dec 2026); WAITLIST_AUTO_INVITE=1 turns it on ---
def waitlist_site(**kw):
    return Site(admin_emails=("boss@example.com",), support_email="support@example.com", waitlist_auto_invite=True, **kw)


def test_waitlist_is_off_by_default_and_only_one_true_word_turns_it_on():
    from mailroom_web.config import load_settings
    from .conftest import SECRET
    base = {"MAILROOM_SECRET_KEY": SECRET}
    off = Site(admin_emails=("boss@example.com",), support_email="support@example.com")
    assert off.settings.waitlist_auto_invite is False
    r = off.client().post("/waitlist/invite", data={"email": "free@example.com"})
    assert r.status_code == 200 and r.json() == {"ok": True} and off.mailer.outbox == []     # same neutral answer, nothing sent
    for word, want in (("", False), ("0", False), ("off", False), ("maybe", False), ("1", True), ("true", True), ("Yes", True), ("ON", True)):
        assert load_settings({**base, "WAITLIST_AUTO_INVITE": word}).waitlist_auto_invite is want, word


def test_waitlist_signup_gets_a_working_invite_with_no_cookie_or_csrf():
    s = waitlist_site()
    r = s.client().post("/waitlist/invite", data={"email": "New@Example.com", "now": "a spreadsheet"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    [m] = s.mailer.outbox
    assert m["to"] == "new@example.com" and "/auth/welcome?token=" in m["body"] and "Congratulations" in m["body"]
    assert "spreadsheet" in m["body"] and "In the CRM, + New contact > Import from a file or account" in m["body"]
    code = re.search(r"start key: (\S+)", m["body"]).group(1)
    with s.factory() as db:
        u = User(email="new@example.com")
        db.add(u)
        db.commit()
        assert payments.redeem(db, u, code) is True


def test_waitlist_invite_once_per_address_and_never_to_an_account():
    s = waitlist_site()
    c = s.client()
    c.post("/waitlist/invite", data={"email": "a@example.com"})
    r = c.post("/waitlist/invite", data={"email": "a@example.com"})
    assert r.json() == {"ok": True} and len(s.mailer.outbox) == 1        # same answer, no second mail
    s.login("member@example.com")
    s.mailer.outbox.clear()
    assert c.post("/waitlist/invite", data={"email": "member@example.com"}).json() == {"ok": True}
    assert c.post("/waitlist/invite", data={"email": "nonsense"}).json() == {"ok": True}
    assert s.mailer.outbox == []


def test_waitlist_invites_have_a_daily_cap_and_an_off_switch():
    s = waitlist_site(waitlist_invites_per_day=2)
    c = s.client()
    for i in range(4):
        c.post("/waitlist/invite", data={"email": f"p{i}@example.com"})
    assert len(s.mailer.outbox) == 2
    off = Site(support_email="support@example.com")
    off.client().post("/waitlist/invite", data={"email": "q@example.com"})
    assert off.mailer.outbox == []


def test_waitlist_failed_mail_leaves_no_live_code_and_big_bodies_are_refused():
    s = waitlist_site()

    def boom(*a, **k):
        raise OSError("smtp down")
    s.mailer.send = boom
    assert s.client().post("/waitlist/invite", data={"email": "f@example.com"}).status_code == 503
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(InviteCode)) == 0
    assert s.client().post("/waitlist/invite", data={"email": "x@example.com", "now": "y" * 5000}).status_code == 413
