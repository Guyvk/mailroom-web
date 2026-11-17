import hashlib
import hmac
import json
import logging
import pathlib
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import payments
from mailroom_web.models import InviteCode, Payment, User, utcnow

from .conftest import Site

SECRET = "whsec-test-0123456789abcdef"
PAYLOADS = pathlib.Path(__file__).parent / "payloads"
HOOK = "/webhooks/lemonsqueezy"


def payload(name, **edit):
    data = json.loads((PAYLOADS / name).read_text())
    for k, v in edit.items():
        data["data"]["attributes"][k] = v
    return json.dumps(data).encode()


def sign(raw, secret=SECRET):
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def post(site, raw, sig=None, client=None):
    c = client or site.client()
    return c.post(HOOK, content=raw, headers={"X-Signature": sign(raw) if sig is None else sig,
                                              "Content-Type": "application/json"})


def paywalled(**kw):
    return Site(payment_required=True, ls_webhook_secret=SECRET, checkout_url="https://pay.example.test/buy",
                admin_emails=("boss@example.com",), **kw)


def rows(site):
    with site.factory() as db:
        return list(db.scalars(select(Payment)))


# --- the webhook -------------------------------------------------------------------

def test_a_valid_paid_order_is_recorded_without_csrf_or_cookie():
    site = paywalled()
    r = post(site, payload("order_created_paid.json"))
    assert r.status_code == 200 and r.json() == {"status": "paid"}
    (p,) = rows(site)
    assert (p.order_id, p.email, p.status, p.amount_cents, p.currency) == ("2001", "buyer@example.com", "paid", 5000, "EUR")


def test_bad_or_missing_signature_is_refused_and_records_nothing():
    site = paywalled()
    raw = payload("order_created_paid.json")
    for sig in ("", "0" * 64, sign(raw, "another-secret"), sign(raw)[:-1] + "0"):
        r = site.client().post(HOOK, content=raw, headers={"X-Signature": sig})
        assert r.status_code == 401, sig
    assert site.client().post(HOOK, content=raw).status_code == 401              # no header at all
    assert rows(site) == []
    assert payments.verify_signature(SECRET, raw, "\u00e9") is False and payments.verify_signature(SECRET, raw, None) is False
    # the body is signed, not just any body: a tampered payload fails
    assert post(site, raw.replace(b"5000", b"9999"), sig=sign(raw)).status_code == 401


def test_without_a_configured_secret_nothing_is_accepted():
    site = Site(payment_required=True)                                              # no LS_WEBHOOK_SECRET
    raw = payload("order_created_paid.json")
    assert site.client().post(HOOK, content=raw, headers={"X-Signature": sign(raw, "")}).status_code == 401
    assert rows(site) == []


def test_repeated_delivery_is_idempotent():
    site = paywalled()
    raw = payload("order_created_paid.json")
    for _ in range(3):
        assert post(site, raw).status_code == 200
    assert len(rows(site)) == 1


def test_refund_locks_again_and_an_old_paid_event_cannot_unlock_after_it():
    site = paywalled()
    post(site, payload("order_created_paid.json"))
    assert post(site, payload("order_refunded.json")).json() == {"status": "refunded"}
    assert rows(site)[0].status == "refunded"
    post(site, payload("order_created_paid.json"))                                  # a late replay
    assert rows(site)[0].status == "refunded" and len(rows(site)) == 1


def test_test_mode_underpaid_and_other_events_never_unlock():
    site = paywalled()
    assert post(site, payload("order_created_test_mode.json")).json() == {"status": "test"}
    assert post(site, payload("order_created_underpaid.json")).json() == {"status": "low"}
    assert post(site, (PAYLOADS / "other_event.json").read_bytes()).json() == {"status": "ignored"}
    assert post(site, payload("order_created_paid.json", currency="USD")).json() == {"status": "low"}
    c = site.login("buyer@example.com")
    assert c.get("/").status_code == 303 and c.get("/").headers["location"] == "/unlock"


def test_garbage_bodies_are_handled():
    site = paywalled()
    for raw in (b"not json", b"[]", b"null", b'{"data": 5}', b'{"meta": [], "data": {}}',
                b'{"meta": {"event_name": "order_created"}, "data": {"id": "1", "attributes": 7}}',
                b'{"meta": {"event_name": "order_created"}, "data": {"id": "1", "attributes": {"status": "paid", "total": "x"}}}',
                b"x" * 200_000):
        r = post(site, raw)
        assert r.status_code in (200, 400, 401, 413), raw[:10]
    assert all(p.status != "paid" for p in rows(site))             # nothing unlocks from garbage


def test_webhook_logs_status_only_never_the_email(caplog):
    site = paywalled()
    caplog.set_level(logging.DEBUG)
    post(site, payload("order_created_paid.json"))
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "outcome=paid" in text and "buyer@example.com" not in text and "Pat Doe" not in text


# --- the paywall ----------------------------------------------------------------------

def test_nothing_is_locked_while_payment_is_off(site):
    c = site.login("a@example.com")
    assert c.get("/").status_code == 200 and c.get("/mailboxes").status_code == 200


def test_unpaid_account_sees_only_unlock_data_legal_and_logout():
    site = paywalled()
    c = site.login("buyer@example.com")
    for path in ("/", "/mailboxes", "/mailboxes/new", "/settings", "/piles/people", "/messages/1"):
        r = c.get(path)
        assert r.status_code == 303 and r.headers["location"] == "/unlock", path
    assert site.post(c, "/mailboxes", dict(label="x", imap_host="h", imap_port="993", username="u",
                                           password="p")).status_code == 303
    with site.factory() as db:
        from mailroom_web.models import Mailbox
        assert db.scalars(select(Mailbox)).all() == []                              # nothing was created
    page = c.get("/unlock")
    assert page.status_code == 200 and "EUR 50" in page.text and "https://pay.example.test/buy" in page.text
    for path in ("/data", "/data/export.zip", "/privacy", "/terms", "/health"):
        assert c.get(path).status_code == 200, path
    assert site.post(c, "/data/delete", {"confirm": "delete"}).status_code == 200      # can always leave
    assert c.get("/").status_code == 303


def test_a_paid_order_unlocks_the_account_with_that_email_even_if_paid_first():
    site = paywalled()
    post(site, payload("order_created_paid.json"))                                  # paid before signing up
    c = site.login("buyer@example.com")
    assert c.get("/").status_code == 200 and c.get("/unlock").status_code == 303
    other = site.login("someone.else@example.com")
    assert other.get("/").status_code == 303


def test_a_refund_locks_the_account_again():
    site = paywalled()
    post(site, payload("order_created_paid.json"))
    c = site.login("buyer@example.com")
    assert c.get("/").status_code == 200
    post(site, payload("order_refunded.json"))
    assert c.get("/").status_code == 303


def test_admins_are_never_locked_and_anonymous_users_still_reach_login():
    site = paywalled()
    assert site.login("boss@example.com").get("/").status_code == 200
    assert site.client().get("/login").status_code == 200 and site.client().get("/").status_code == 303


def test_no_morning_mail_for_a_locked_account():
    from mailroom_web import morning
    from mailroom_web.mailer import MemoryMailer
    from .test_morning import TUE, add_waiting, set_user
    from .helpers import make_mailbox
    site = paywalled()
    u, mb = make_mailbox(site, email="buyer@example.com", username="me@example.com")
    set_user(site, "buyer@example.com", timezone="Europe/Amsterdam")
    add_waiting(site, u, mb, "a@x.org", 2, "S")
    m = MemoryMailer()
    assert morning.send_due(site.factory, site.settings, site.box, m, TUE) == 0
    post(site, payload("order_created_paid.json"))
    assert morning.send_due(site.factory, site.settings, site.box, m, TUE) == 1


# --- invite codes ----------------------------------------------------------------------

def test_admin_makes_single_use_codes_that_unlock_a_beta_account():
    site = paywalled()
    boss = site.login("boss@example.com")
    r = site.post(boss, "/admin/invites", {"count": "2"})
    assert r.status_code == 200 and "Shown only once" in r.text
    import re
    codes = re.findall(r"<code>([^<]+)</code>", r.text)
    assert len(codes) == 2
    with site.factory() as db:
        stored = [c.code_hash for c in db.scalars(select(InviteCode))]
    assert all(c not in stored for c in codes) and all(len(h) == 64 for h in stored)     # only hashes kept
    a = site.login("a@example.com")
    assert a.get("/").status_code == 303
    assert site.post(a, "/unlock", {"code": "wrong"}).headers["location"] == "/unlock?bad=1"
    assert "not valid" in a.get("/unlock?bad=1").text
    assert site.post(a, "/unlock", {"code": codes[0]}).headers["location"] == "/"
    assert a.get("/").status_code == 200
    b = site.login("b@example.com")
    assert site.post(b, "/unlock", {"code": codes[0]}).headers["location"] == "/unlock?bad=1"   # already used
    assert site.post(b, "/unlock", {"code": codes[1]}).headers["location"] == "/"


def test_only_admins_can_make_codes_and_the_form_needs_csrf():
    site = paywalled()
    user = site.login("a@example.com")
    assert site.post(user, "/admin/invites", {"count": "1"}).status_code == 404
    boss = site.login("boss@example.com")
    assert boss.post("/admin/invites", data={"count": "1"}).status_code == 403
    with site.factory() as db:
        assert db.scalars(select(InviteCode)).all() == []


def test_a_code_cannot_be_spent_twice_in_a_race():
    site = paywalled()
    with site.factory() as db:
        (code,) = payments.new_invite_codes(db, 1)
        users = [User(email=f"u{i}@x.org") for i in range(2)]
        db.add_all(users)
        db.commit()
        wins = [payments.redeem(db, u, code) for u in users]
    assert wins == [True, False]


def test_admin_page_shows_payment_counts_without_emails_or_codes():
    site = paywalled()
    post(site, payload("order_created_paid.json"))
    boss = site.login("boss@example.com")
    site.post(boss, "/admin/invites", {"count": "3"})
    page = boss.get("/admin").text
    assert "orders paid" in page and "0 / 3" in page and "buyer@example.com" not in page


# --- deletion keeps the accounting record, not the address --------------------------------

def test_delete_everything_blanks_the_email_on_orders_and_frees_the_code():
    site = paywalled()
    post(site, payload("order_created_paid.json"))
    c = site.login("buyer@example.com")
    site.post(c, "/data/delete", {"confirm": "delete"})
    (p,) = rows(site)
    assert p.email == "" and p.order_id == "2001" and p.amount_cents == 5000 and p.status == "paid"
    again = site.login("buyer@example.com")                       # signing up again: the blank order no longer matches
    assert again.get("/").status_code == 303


def test_a_user_who_redeemed_a_code_can_delete_their_account():
    site = paywalled()
    with site.factory() as db:
        (code,) = payments.new_invite_codes(db, 1)
    a = site.login("a@example.com")
    site.post(a, "/unlock", {"code": code})
    assert site.post(a, "/data/delete", {"confirm": "delete"}).status_code == 200
    with site.factory() as db:
        (ic,) = db.scalars(select(InviteCode))
        assert ic.used_by_user_id is None


def test_settings_come_from_the_environment():
    from mailroom_web.config import load_settings
    s = load_settings({"MAILROOM_SECRET_KEY": "k" * 32, "PAYMENT_REQUIRED": "1", "LS_WEBHOOK_SECRET": " abc ",
                       "CHECKOUT_URL": "https://pay.example.test/x"})
    assert s.payment_required and s.ls_webhook_secret == "abc" and s.price_cents == 5000
    assert not load_settings({"MAILROOM_SECRET_KEY": "k" * 32}).payment_required


# --- review findings -----------------------------------------------------------------------

def test_a_deleted_accounts_invite_code_cannot_be_used_again():
    site = paywalled()
    with site.factory() as db:
        (code,) = payments.new_invite_codes(db, 1)
    a = site.login("a@example.com")
    site.post(a, "/unlock", {"code": code})
    site.post(a, "/data/delete", {"confirm": "delete"})
    b = site.login("b@example.com")
    assert site.post(b, "/unlock", {"code": code}).headers["location"] == "/unlock?bad=1"
    with site.factory() as db:
        assert payments.counts(db)["invites_used"] == 1


def test_a_replayed_or_late_event_never_writes_a_deleted_address_back():
    site = paywalled()
    post(site, payload("order_created_paid.json"))
    c = site.login("buyer@example.com")
    site.post(c, "/data/delete", {"confirm": "delete"})
    post(site, payload("order_created_paid.json"))
    post(site, payload("order_refunded.json"))
    assert rows(site)[0].email == ""
    assert site.login("buyer@example.com").get("/").status_code == 303               # not unlocked by a replay


def test_a_partial_refund_does_not_lock_a_paying_customer():
    site = paywalled()
    post(site, payload("order_created_paid.json"))
    raw = json.dumps({**json.loads(payload("order_refunded.json")),
                      "data": {**json.loads(payload("order_refunded.json"))["data"],
                               "attributes": {**json.loads(payload("order_refunded.json"))["data"]["attributes"],
                                              "status": "partial_refund", "refunded": False}}}).encode()
    assert post(site, raw).json() == {"status": "ignored"}
    assert rows(site)[0].status == "paid" and site.login("buyer@example.com").get("/").status_code == 200


def test_price_is_checked_without_tax_and_currency_and_price_are_settings():
    site = paywalled()
    assert post(site, payload("order_created_paid.json", subtotal=4100, tax=860, total=4960)).json() == {"status": "low"}
    assert post(site, payload("order_created_paid.json", subtotal=5000, tax=0, total=5000, id="x")).status_code == 200
    s2 = Site(payment_required=True, ls_webhook_secret=SECRET, payment_currency="USD", price_cents=9900)
    raw = payload("order_created_paid.json", currency="USD", subtotal=9900, tax=0, total=9900)
    assert post(s2, raw).json() == {"status": "paid"}
    from mailroom_web.config import load_settings
    s = load_settings({"MAILROOM_SECRET_KEY": "k" * 32, "PRICE_CENTS": "4900", "PAYMENT_CURRENCY": "usd",
                       "PAYMENT_ACCEPT_TEST": "1"})
    assert (s.price_cents, s.payment_currency, s.payment_accept_test) == (4900, "USD", True)


def test_payment_required_without_a_webhook_secret_refuses_to_start():
    import pytest as _p
    from mailroom_web.config import ConfigError, load_settings
    with _p.raises(ConfigError):
        load_settings({"MAILROOM_SECRET_KEY": "k" * 32, "PAYMENT_REQUIRED": "1"})


def test_signed_but_odd_payloads_never_cause_a_500():
    site = paywalled()
    base = json.loads(payload("order_created_paid.json"))
    for edit in ({"total": float("inf"), "subtotal": float("inf")}, {"total": 10 ** 40, "subtotal": 10 ** 40},
                 {"user_email": "a\x00b@x.org"}, {"total": None, "subtotal": None}, {"currency": 5}):
        d = json.loads(json.dumps(base, default=str))
        d["data"]["attributes"].update(edit)
        d["data"]["id"] = "odd-" + str(abs(hash(str(edit))))
        raw = json.dumps(d).encode()
        assert post(site, raw).status_code == 200, edit
    deep = b"[" * 5000 + b"]" * 5000
    assert post(site, deep).status_code in (400, 401, 200)


def test_a_duplicate_delivery_race_is_not_an_error(monkeypatch):
    from sqlalchemy.exc import IntegrityError
    site = paywalled()
    with site.factory() as db:
        calls = {"n": 0}
        real = db.commit

        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                db.rollback()
                db.add(Payment(order_id="2001", email="buyer@example.com", status="paid", amount_cents=5000, currency="EUR"))
                real()
                raise IntegrityError("x", {}, Exception("dup"))
            return real()
        monkeypatch.setattr(db, "commit", flaky)
        out = payments.apply_event(db, site.settings, json.loads(payload("order_created_paid.json")))
    assert out == "paid" and len(rows(site)) == 1


def test_bound_values_never_appear_in_database_errors():
    from mailroom_web import db as dbmod
    from sqlalchemy import text
    eng = dbmod.make_engine("sqlite://")
    try:
        with eng.connect() as c:
            c.execute(text("insert into nope (a) values (:a)"), {"a": "secret@example.com"})
    except Exception as e:
        assert "secret@example.com" not in str(e)


def test_big_webhook_bodies_are_cut_off_before_they_are_buffered():
    site = paywalled()
    r = site.client().post(HOOK, content=b"x" * 500_000, headers={"X-Signature": "0" * 64})
    assert r.status_code == 413


def test_locked_accounts_get_no_sync_no_queued_reply_no_export_or_health_mail():
    from datetime import datetime, timezone
    from mailroom_web import exports_mail, notify, worker
    from mailroom_web.mailer import MemoryMailer
    from mailroom_web.models import Mailbox, Outbox
    from .fakeimap import FakeServer
    from .helpers import make_mailbox
    site = paywalled()
    u, mb = make_mailbox(site, email="buyer@example.com", username="me@example.com")
    now = utcnow() + timedelta(hours=3)
    with site.factory() as db:
        db.add(Outbox(user_id=u, mailbox_id=mb, status="queued", send_after=utcnow(), to_json='["x@y.org"]',
                      body_text="hello", subject="Re: hi", body_hash="h", body_len=5, to_count=1))
        db.get(Mailbox, mb).smtp_host = "smtp.example.com"
        user = db.get(User, u)
        user.export_monthly = True
        db.get(Mailbox, mb).failing_since = utcnow() - timedelta(hours=3)
        db.get(Mailbox, mb).fail_count = 3
        db.commit()
    from .fakesend import FakeTransport
    tr, mailer, srv = FakeTransport(), MemoryMailer(), FakeServer()
    ok = worker.sweep(site.factory, site.settings, site.box, srv.connect, now=now, force=True,
                      transport=tr, mailer=mailer)
    assert ok == (0, 0) and tr.sent == [] and srv.commands == []
    assert [m for m in mailer.outbox if m["to"] == "buyer@example.com"] == []
    assert exports_mail.send_monthly(site.factory, site.settings, mailer, now) == 0
    post(site, payload("order_created_paid.json"))                    # paying unlocks all of it
    worker.sweep(site.factory, site.settings, site.box, srv.connect, now=now, force=True, transport=tr, mailer=mailer)
    assert len(tr.sent) == 1 and srv.commands


def test_the_buy_link_prefills_the_email_and_carries_the_account_id():
    site = paywalled()
    c = site.login("buyer@example.com")
    page = c.get("/unlock").text
    assert "checkout%5Bemail%5D=buyer%40example.com" in page.replace("&amp;", "&") and "custom%5D%5Buser_id%5D=1" in page.replace("&amp;", "&")
    # a payment that names the account unlocks it even if the billing address differs
    d = json.loads(payload("order_created_paid.json", user_email="billing@other.example"))
    d["meta"]["custom_data"] = {"user_id": "1"}
    assert post(site, json.dumps(d).encode()).json() == {"status": "paid"}
    assert c.get("/").status_code == 200


def test_free_prefixes_match_whole_path_segments_only():
    site = paywalled()
    c = site.login("buyer@example.com")
    assert c.get("/database").status_code == 303 or c.get("/database").status_code == 404
    assert c.get("/data/changes").status_code == 200 and c.get("/dataset").status_code != 200


def test_managed_mode_needs_the_database_at_the_newest_migration(tmp_path):
    import pytest as _p
    from alembic import command
    from mailroom_web import db as dbmod
    from .test_hosting import alembic_cfg
    url = f"sqlite:///{tmp_path}/h.db"
    command.upgrade(alembic_cfg(url), "0001")
    eng = dbmod.make_engine(url)
    with _p.raises(dbmod.SchemaNotReady):
        dbmod.init_db(eng, managed=True)
    command.upgrade(alembic_cfg(url), "head")
    dbmod.init_db(eng, managed=True)
    eng.dispose()
