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
    assert (p.order_id, p.email, p.status, p.amount_cents, p.currency) == ("2001", "buyer@example.com", "paid", 6050, "EUR")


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
    assert post(site, raw.replace(b"6050", b"9999"), sig=sign(raw)).status_code == 401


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
        assert r.status_code in (200, 400, 401), raw[:10]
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
    assert p.email == "" and p.order_id == "2001" and p.amount_cents == 6050 and p.status == "paid"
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
