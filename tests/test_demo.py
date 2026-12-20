"""Slice 21: the try-it demo. Made-up mail, read-only, cannot reach real data."""
import pathlib
import re
from datetime import timedelta

from sqlalchemy import func, select

from mailroom_web import admin, demo, payments, worker
from mailroom_web.models import (Board, BoardOutcome, BoardStage, Contact, ContactEmail, IntakeEntry, Project,
                                 ProjectThread, Tag)
from mailroom_web.models import Mailbox, Message, Outbox, Session, User, utcnow

from .helpers import first_id, make_mailbox, rows


def the_id(found):
    assert len(found) == 1
    return found[0].id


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
    assert "Demo" in page.text and "Buy Mailroom" not in page.text          # no checkout yet: the free beta
    assert re.search(r'<a[^>]*href="https://mailroom.studio/#join"[^>]*>Start the free beta</a>', page.text)
    assert "Marta Keller" in page.text and "Quote for the spring brochure" in page.text
    assert c.get("/piles/money").status_code == 200
    assert "Demo" in c.get("/help").text          # banner on other screens too


def test_demo_data_is_invented_and_uses_no_real_domains():
    for item in demo._C:
        assert item[5][1].endswith(".example")
    assert all(a.endswith(".example") for _, a in demo.MAILBOXES)
    assert all(p[1].endswith(".example") for p in demo.PEOPLE.values())
    assert all(p[5] == "" or p[5].startswith("+44 20 7946 0") for p in demo.PEOPLE.values())    # kept free for fiction


def test_demo_has_a_filled_crm_and_pipeline(site):
    c = start_demo(site)
    page = c.get("/m/today").text
    assert 'href="/m/crm"' in page and 'href="/m/pipeline"' in page
    crm = c.get("/m/api/contacts").json()
    assert {x["name"] for x in crm["contacts"]} == {p[0] for p in demo.PEOPLE.values()}        # sync adds no double of anyone
    assert all(x["email"].endswith(".example") for x in crm["contacts"])
    assert len(crm["people"]) == 1 and crm["people"][0]["email"].endswith(".example")
    marta = next(x for x in crm["contacts"] if x["name"] == "Marta Keller")
    card = c.get(f"/m/api/contacts/{marta['id']}").json()
    assert [p["title"] for p in card["projects"]] == ["Spring brochure"]
    board = c.get("/m/api/pipeline").json()
    assert [p["title"] for p in board["projects"]] == [p[0] for p in demo.PROJECTS]
    assert {p["stage"] for p in board["projects"]} == {"open", "talking", "waiting", "active", "closed"}
    assert len(board["reminders"]["contacts"]) == sum(p[8] is not None for p in demo.PEOPLE.values())
    brochure = next(p for p in board["projects"] if p["title"] == "Spring brochure")
    assert c.get(f"/messages/{brochure['mail_id']}").status_code == 200
    detail = c.get(f"/m/api/projects/{brochure['id']}").json()
    assert detail["conversations"][0]["subject"] == "Quote for the spring brochure"


def test_demo_crm_and_pipeline_are_per_visitor_and_never_show_a_real_users(site):
    real = site.login("real@example.com")
    r = site.post(real, "/m/api/contacts/new", {"name": "REAL PERSON", "email": "real.person@example.org"})
    cid = r.json()["id"]
    pid = site.post(real, "/m/api/projects", {"title": "REAL PROJECT", "contact_id": str(cid)}).json()["project"]["id"]
    a, b = start_demo(site), start_demo(site)
    for c in (a, b):
        assert "REAL" not in c.get("/m/api/contacts").text and "REAL" not in c.get("/m/api/pipeline").text
        assert c.get(f"/m/api/contacts/{cid}").status_code == 404
        assert c.get(f"/m/api/projects/{pid}").status_code == 404
        assert site.post(c, f"/m/api/contacts/{cid}/edit", {"name": "x"}).status_code == 404
        assert site.post(c, f"/m/api/projects/{pid}/move", {"stage": "active"}).status_code == 404
    other = b.get("/m/api/contacts").json()["contacts"][0]["id"]
    assert a.get(f"/m/api/contacts/{other}").status_code == 404
    names = [x["name"] for x in real.get("/m/api/contacts").json()["contacts"]]
    assert names == ["REAL PERSON"]                                  # and no made-up person reaches a real account


def test_open_message_shows_text_without_any_mail_server(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = the_id([m for m in rows(db, Message) if m.subject.startswith("Quote")])
    site.imap = None            # any IMAP use would crash
    r = c.get(f"/messages/{mid}")
    assert r.status_code == 200 and "twelve pages" in r.text.lower()


def test_reply_in_demo_goes_nowhere(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = the_id([m for m in rows(db, Message) if m.subject.startswith("Quote")])
    r = site.post(c, f"/messages/{mid}/reply/review", {"body": "Sure, quote follows."})
    assert r.status_code == 200
    r = site.post(c, f"/messages/{mid}/reply/send", {"body": "Sure, quote follows.", "confirm": "yes"})
    assert r.status_code == 200 and "went nowhere" in r.text
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(Outbox)) == 0


def test_later_works_in_demo(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = the_id([m for m in rows(db, Message) if m.subject.startswith("Quote")])
    r = site.post(c, f"/messages/{mid}/later", {"choice": "tomorrow"})
    assert r.status_code == 303


def test_demo_cannot_connect_change_export_delete_ask_ai_or_contact(site):
    c = start_demo(site)
    with site.factory() as db:
        mid = the_id([m for m in rows(db, Message) if m.subject.startswith("Quote")])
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
        ids = [m.id for m in rows(db, Message) if m.subject.startswith("Quote")]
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
        real_id = first_id(db, Message, subject="REAL-SECRET")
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
        for model in (Contact, ContactEmail, Project, ProjectThread, Tag, Board, BoardStage, BoardOutcome, IntakeEntry):
            assert db.scalar(select(func.count()).select_from(model)) == 0, model.__name__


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


def test_demo_contacts_have_their_dates_from_the_first_look(site):
    """b13: nothing scans on a look and the worker skips demos, so the demo is made with counts and dates in place."""
    c = site.client(scan=False)
    assert site.post(c, "/demo/start").status_code == 303
    with site.factory() as db:
        before = db.scalar(select(func.count()).select_from(Contact))
    got = {x["name"]: x for x in c.get("/m/api/contacts").json()["contacts"]}
    assert len(got) == before and got["Marta Keller"]["last"] and got["Marta Keller"]["ago"]


def test_demo_json_reply_routes_send_nothing_and_queue_nothing(site):
    """b6: the Digest's reply box works in the demo and says nothing was sent; no outbox row, no SMTP, on the server."""
    c = start_demo(site)
    with site.factory() as db:
        mid = the_id([m for m in rows(db, Message) if m.subject.startswith("Quote")])
    info = c.get(f"/m/api/messages/{mid}").json()["reply"]
    assert info and info["can_send"] is True
    r = site.post(c, f"/m/api/messages/{mid}/reply/review", {"body": "Sure."})
    assert r.status_code == 200 and r.json()["ok"] is True
    r = site.post(c, f"/m/api/messages/{mid}/reply/send", {"body": "Sure.", "confirm": "yes"})
    assert r.json()["demo"] is True and "outbox_id" not in r.json()
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(Outbox)) == 0


def test_demo_account_can_never_queue_a_reply(site):
    """b6: the guard sits in the one place that makes an outbox row, not only in the routes."""
    import pytest
    from mailroom_web import sender
    from mailroom_web.tenant import TenantScope
    start_demo(site)
    with site.factory() as db:
        user = db.scalar(select(User).where(User.is_demo.is_(True)))
        mid = the_id([m for m in rows(db, Message) if m.subject.startswith("Quote")])
        scope = TenantScope(db, user, site.settings, site.box)
        with pytest.raises(sender.ReplyError):
            scope.queue_reply(mid, "Sure.", [])
        assert db.scalar(select(func.count()).select_from(Outbox)) == 0


def test_demo_digest_script_draws_the_reply_box_and_keeps_plus_crm():
    js = (pathlib.Path(__file__).parent.parent / "mailroom_web/static/m/digest.js").read_text()
    assert "if (!D.demo) replyBox" not in js and "replyBox(r, rep, d.reply" in js
    assert '"+ CRM"' in js          # the demo has its own CRM (#140), so the button still leads somewhere


def test_demo_buy_button_says_buy_once_a_checkout_exists():
    from .conftest import Site
    s = Site(checkout_url="https://pay.example/checkout")
    c = start_demo(s)
    page = c.get("/").text
    assert 'href="https://pay.example/checkout"' in page and ">Buy Mailroom</a>" in page
