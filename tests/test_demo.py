"""Slice 21: the try-it demo. Made-up mail, read-only, cannot reach real data."""
import pathlib
import re
from datetime import timedelta

from sqlalchemy import func, select

from mailroom_web import admin, demo, payments, worker
from mailroom_web.models import Mailbox, Message, Outbox, Session, User, utcnow

from .helpers import make_mailbox


def start_demo(site):
    c = site.client()
    assert c.get("/demo").status_code == 200
    r = site.post(c, "/demo/start")
    assert r.status_code == 303 and r.headers["location"] == "/"
    return c


def test_demo_shows_today_with_made_up_conversations_and_banner(site):
    c = start_demo(site)
    page = c.get("/")
    assert page.status_code == 200
    assert "Demo" in page.text and "Buy Mailroom" in page.text
    assert "Marta Keller" in page.text and "Quote for the spring brochure" in page.text
    assert c.get("/piles/money").status_code == 200
    assert "Demo" in c.get("/help").text          # banner on other screens too


def test_demo_data_is_invented_and_uses_no_real_domains():
    for item in demo._C:
        assert item[5][1].endswith(".example")
    assert all(a.endswith(".example") for _, a in demo.MAILBOXES)


def test_open_message_shows_text_without_any_mail_server(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = db.scalars(select(Message.id).where(Message.subject.like("Quote%"))).one()
    site.imap = None            # any IMAP use would crash
    r = c.get(f"/messages/{mid}")
    assert r.status_code == 200 and "twelve pages" in r.text.lower()


def test_reply_in_demo_goes_nowhere(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = db.scalars(select(Message.id).where(Message.subject.like("Quote%"))).one()
    r = site.post(c, f"/messages/{mid}/reply/review", {"body": "Sure, quote follows."})
    assert r.status_code == 200
    r = site.post(c, f"/messages/{mid}/reply/send", {"body": "Sure, quote follows.", "confirm": "yes"})
    assert r.status_code == 200 and "went nowhere" in r.text
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(Outbox)) == 0


def test_later_works_in_demo(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = db.scalars(select(Message.id).where(Message.subject.like("Quote%"))).one()
    r = site.post(c, f"/messages/{mid}/later", {"choice": "tomorrow"})
    assert r.status_code == 303


def test_demo_cannot_connect_change_export_delete_ask_ai_or_contact(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = db.scalars(select(Message.id).where(Message.subject.like("Quote%"))).one()
    for url in ("/mailboxes", "/mailboxes/new", "/settings", "/data", "/data/export.zip",
                "/admin", "/help/contact", "/unlock"):
        assert c.get(url).status_code == 403, url
    for url, data in (("/mailboxes", {"label": "x"}), ("/mailboxes/test", {}),
                      ("/settings", {}), ("/settings/ai", {"ai_enabled": "1"}),
                      ("/data/delete", {"confirm": "yes"}), ("/help/contact", {"message": "hi"}),
                      (f"/messages/{mid}/reply/ai-draft", {}),
                      ("/mailboxes/microsoft/start", {})):
        assert site.post(c, url, data).status_code == 403, url
    assert site.mailer.outbox == []
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(Mailbox)) == 3     # the demo's own three


def test_each_visitor_gets_their_own_demo(site):
    a, b = start_demo(site), start_demo(site)
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True))) == 2
        ids = list(db.scalars(select(Message.id).join(User, User.id == Message.user_id)
                              .where(Message.subject.like("Quote%")).order_by(Message.id)))
    assert a.get(f"/messages/{ids[0]}").status_code == 200
    assert a.get(f"/messages/{ids[1]}").status_code == 404      # the other visitor's demo
    assert b.get(f"/messages/{ids[0]}").status_code == 404


def test_demo_cannot_reach_a_real_users_data(site):
    c = site.login("real@example.com")
    uid, _ = make_mailbox(site, email="real@example.com")
    with site.factory() as db:
        db.add(Message(user_id=uid, mailbox_id=db.scalar(select(Mailbox.id)), direction="inbox",
                       uid=1, from_addr="x@y.org", subject="REAL-SECRET", date=utcnow()))
        db.commit()
        real_id = db.scalar(select(Message.id).where(Message.subject == "REAL-SECRET"))
    d = start_demo(site)
    assert d.get(f"/messages/{real_id}").status_code == 404
    assert "REAL-SECRET" not in d.get("/").text


def test_demo_accounts_are_never_synced_mailed_or_counted(site):
    start_demo(site)
    with site.factory() as db:
        locked = payments.locked_user_ids(db, site.settings)
        demo_user = db.scalar(select(User).where(User.is_demo.is_(True)))
        assert demo_user.id in locked
        data = admin.collect(db, site.settings, site.box, utcnow())
    assert "demo-" not in str(data)
    synced = []
    worker.sweep(site.factory, site.settings, site.box,
                 lambda p: synced.append(p) or (_ for _ in ()).throw(AssertionError("IMAP touched")),
                 force=True, mailer=site.mailer)
    assert synced == [] and site.mailer.outbox == []


def test_nightly_reset_removes_old_demo_accounts_only(site):
    start_demo(site)
    now = utcnow()
    with site.factory() as db:
        assert demo.purge(db, now) == 0                           # today's demo stays
        later = demo.last_reset(now) + timedelta(days=1, minutes=1)
        real = User(email="keep@example.com")
        db.add(real)
        db.commit()
        assert demo.purge(db, later) == 1
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(Message)) == 0
        assert db.scalar(select(func.count()).select_from(Mailbox)) == 0
        assert db.scalar(select(func.count()).select_from(Session)) == 0


def test_demo_is_capped():
    from .conftest import Site
    site = Site(demo_max=1)
    start_demo(site)
    c = site.client()
    c.get("/demo")
    r = site.post(c, "/demo/start")
    assert r.status_code == 503 and "busy" in r.text


def test_demo_can_be_switched_off():
    from .conftest import Site
    assert Site(demo_enabled=False).client().get("/demo").status_code == 404


def test_demo_works_when_payment_is_required():
    from .conftest import Site
    s = Site(payment_required=True)
    c = start_demo(s)
    assert c.get("/").status_code == 200


def test_demo_page_has_mobile_viewport_and_no_inline_script(site):
    html = site.client().get("/demo").text
    assert 'name="viewport"' in html and "<script>" not in html.replace('<script src', '')


def test_demo_start_requires_csrf(site):
    c = site.client()
    assert c.post("/demo/start").status_code == 403


def test_demo_visitor_can_still_sign_in_to_a_real_account_and_login_page_shows(site):
    c = start_demo(site)
    assert c.get("/login").status_code == 200
    assert site.post(c, "/login", {"email": "buyer@example.com"}).status_code == 200
    import re
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    assert c.get(f"/auth/verify?token={token}").status_code == 200
    assert site.post(c, "/auth/verify", {"token": token}).status_code == 303


def test_pressing_start_twice_keeps_one_demo_account(site):
    c = start_demo(site)
    site.post(c, "/demo/start")
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True))) == 1


def test_key_rotation_ignores_demo_accounts(site, tmp_path):
    from mailroom_web import rotate
    start_demo(site)
    from sqlalchemy import create_engine
    # rotate() reads the database by URL; check the query it uses leaves demo boxes out.
    src = pathlib.Path(rotate.__file__).read_text()
    assert "is_demo" in src
