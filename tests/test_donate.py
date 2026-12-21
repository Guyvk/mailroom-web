"""21 Dec 2026: the chip-in note for friends (free accounts), the day counter and the donation webhook."""
import hashlib
import hmac
import json
import re
import time
from datetime import timedelta

from sqlalchemy import select, update

from mailroom_web import donate, payments
from mailroom_web.models import InviteCode, Payment, User, utcnow

from .conftest import SECRET, Site

DONATE = "https://donate.example/chip-in"
SECRET_WH = "whsec_test"
LINK = "plink_donate123"


def donate_site(**kw):
    return Site(admin_emails=("boss@example.com",), donate_url=DONATE, donate_link_id=LINK,
                stripe_webhook_secret=SECRET_WH, support_email="support@example.com", **kw)


def make_friend(s, email="friend@example.com", days=10):
    """A signed-in free account: unlocked by a used invite code."""
    c = s.login(email)
    with s.factory() as db:
        u = db.scalar(select(User).where(User.email == email))
        code = payments.new_invite_codes(db, 1)[0]
        assert payments.redeem(db, u, code)
        db.execute(update(User).where(User.id == u.id).values(active_days=days, active_last_day="2000-01-01"))
        db.commit()
        uid = u.id
    return c, uid


def digest(c):
    return c.get("/m/today").text


# --- the day counter ---------------------------------------------------------------------------------
def test_a_day_is_counted_once_per_local_day_with_one_guarded_update():
    s = donate_site()
    c = s.login("a@example.com")
    for _ in range(4):
        c.get("/m/today")
    with s.factory() as db:
        u = db.scalar(select(User).where(User.email == "a@example.com"))
        assert u.active_days == 1 and u.active_last_day


def test_next_local_day_counts_again_and_the_zone_decides_the_day():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 21, 23, 30, tzinfo=timezone.utc)
    assert donate.local_day(now, "UTC") == "2026-12-21"
    assert donate.local_day(now, "Asia/Tokyo") == "2026-12-22"
    assert donate.local_day(now, "Not/AZone") == "2026-12-21"
    s = donate_site()
    s.login("a@example.com")
    with s.factory() as db:
        u = db.scalar(select(User).where(User.email == "a@example.com"))
        n = u.active_days
        assert donate.count_day(db, u, "UTC", now) is True and u.active_days == n + 1
        assert donate.count_day(db, u, "UTC", now + timedelta(minutes=5)) is False        # same day: no query, no count
        assert donate.count_day(db, u, "UTC", now + timedelta(hours=1)) is True            # past midnight
    with s.factory() as other, s.factory() as db:
        stale = other.get(User, u.id)                                                        # a copy that missed the update
        stale.active_last_day = None
        assert donate.count_day(db, db.get(User, u.id), "UTC", now + timedelta(hours=2)) is False    # today is already counted
        other.expunge(stale)
        assert donate.count_day(db, stale, "UTC", now + timedelta(hours=2)) is False        # the guard holds in the database


def test_demo_users_are_never_counted_and_static_and_api_calls_do_not_count():
    s = donate_site()
    from .test_demo import start_demo
    c = start_demo(s)
    c.get("/m/today")
    with s.factory() as db:
        assert db.scalar(select(User.active_days).where(User.is_demo.is_(True))) == 0
        assert donate.count_day(db, db.scalar(select(User).where(User.is_demo.is_(True))), "UTC") is False
    f, uid = make_friend(s)
    f.get("/m/api/digest/status")
    f.get("/static/theme.js")
    with s.factory() as db:
        assert db.get(User, uid).active_days == 10


# --- the card ----------------------------------------------------------------------------------------
def test_card_shows_for_a_free_account_from_day_ten_and_not_before():
    s = donate_site()
    c, uid = make_friend(s, days=8)          # today's look makes it 9 ... then 10
    assert "Enjoying Mailroom?" not in digest(c)
    with s.factory() as db:
        db.execute(update(User).where(User.id == uid).values(active_days=10, active_last_day="2000-01-01"))
        db.commit()
    page = digest(c)
    assert "Enjoying Mailroom?" in page and "You use it for free as a friend. If it helps you, you can chip in what you like." in page
    assert f'href="{DONATE}" target="_blank" rel="noopener noreferrer"' in page and ">Not now<" in page


def test_nothing_shows_while_donate_url_is_empty():
    s = Site(admin_emails=("boss@example.com",), support_email="support@example.com")
    c, _ = make_friend(s)
    assert "Enjoying Mailroom?" not in digest(c) and "You use Mailroom for free" not in c.get("/settings?page=account").text


def test_paid_admin_and_demo_accounts_never_see_it():
    s = donate_site()
    c, uid = make_friend(s, "paid@example.com", days=30)
    with s.factory() as db:
        db.add(Payment(order_id="cs_1", email="paid@example.com", status="paid", amount_cents=5000, currency="EUR"))
        db.commit()
    assert "Enjoying Mailroom?" not in digest(c) and "You use Mailroom for free" not in c.get("/settings?page=account").text
    boss = s.login("boss@example.com")
    with s.factory() as db:
        b = db.scalar(select(User).where(User.email == "boss@example.com"))
        code = payments.new_invite_codes(db, 1)[0]
        payments.redeem(db, b, code)
        db.execute(update(User).where(User.id == b.id).values(active_days=50))
        db.commit()
    assert "Enjoying Mailroom?" not in digest(boss)
    bought, _ = make_friend(s, "nocode@example.com", days=30)        # an account with no used code is not a friend either
    with s.factory() as db:
        db.execute(update(InviteCode).values(used_by_user_id=None))
        db.commit()
    assert "Enjoying Mailroom?" not in digest(bought)
    from .test_demo import start_demo
    d = start_demo(s)
    assert "Enjoying Mailroom?" not in d.get("/m/today").text


def test_not_now_hides_it_for_60_days_and_comes_back_after():
    s = donate_site()
    c, uid = make_friend(s)
    assert "Enjoying Mailroom?" in digest(c)
    r = s.post(c, "/donate/hide", {})
    assert r.status_code == 303
    with s.factory() as db:
        until = db.get(User, uid).donate_hide_until
    assert timedelta(days=59) < until - utcnow() <= timedelta(days=60)
    assert "Enjoying Mailroom?" not in digest(c)
    with s.factory() as db:
        db.execute(update(User).where(User.id == uid).values(donate_hide_until=utcnow() - timedelta(minutes=1)))
        db.commit()
    assert "Enjoying Mailroom?" in digest(c)
    r = c.post("/donate/hide", data={"csrf_token": s.csrf(c)}, headers={"X-Requested-With": "fetch"})
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_hide_needs_csrf_and_a_signed_in_user():
    s = donate_site()
    c, _ = make_friend(s)
    assert c.post("/donate/hide", data={}).status_code == 403
    assert s.post(s.client(), "/donate/hide", {}).status_code == 303          # not signed in: sent to log in, nothing hidden


def test_account_page_line_for_free_accounts():
    s = donate_site()
    c, _ = make_friend(s, days=1)
    page = c.get("/settings?page=account").text
    assert "You use Mailroom for free." in page and f'href="{DONATE}"' in page and 'rel="noopener noreferrer"' in page


def test_export_holds_the_counter_and_delete_everything_removes_it():
    import io
    import zipfile
    s = donate_site()
    c, uid = make_friend(s)
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    prefs = json.loads(z.read("preferences.json"))
    assert prefs["usage"]["days_opened"] >= 10
    r = s.post(c, "/data/delete", {"confirm": "delete"})
    with s.factory() as db:
        assert db.get(User, uid) is None


def test_privacy_text_names_the_day_counter():
    s = donate_site()
    text = re.sub(r"<[^>]+>", " ", s.client().get("/privacy").text)
    assert "a count of the days you opened mailroom" in " ".join(text.split()).lower()


# --- the webhook ---------------------------------------------------------------------------------------
def event(session_id="cs_d1", amount=500, link=LINK, intent="pi_d1", email="giver@example.com", livemode=True, kind="checkout.session.completed", **extra):
    obj = {"id": session_id, "payment_status": "paid", "amount_total": amount, "amount_subtotal": amount, "currency": "eur",
           "customer_details": {"email": email}, "payment_intent": intent, "livemode": livemode, "payment_link": link,
           "total_details": {"amount_tax": 0}}
    obj.update(extra)
    return {"type": kind, "data": {"object": obj}}


def hook(s, payload):
    raw = json.dumps(payload).encode()
    t = str(int(time.time()))
    sig = hmac.new(SECRET_WH.encode(), t.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return s.client().post("/webhooks/stripe", content=raw, headers={"Stripe-Signature": f"t={t},v1={sig}", "Content-Type": "application/json"})


def test_donation_of_5_and_80_euro_is_its_own_status_and_unlocks_and_mails_nothing():
    s = donate_site(payment_required=True)
    for sid, amount in (("cs_d5", 500), ("cs_d80", 8000)):
        r = hook(s, event(sid, amount, intent="pi_" + sid))
        assert r.status_code == 200 and r.json() == {"status": "donation"}
    assert s.mailer.outbox == []
    with s.factory() as db:
        rows = {p.order_id: p for p in db.scalars(select(Payment))}
        assert {k: (v.status, v.amount_cents) for k, v in rows.items()} == {"cs_d5": ("donation", 500), "cs_d80": ("donation", 8000)}
        u = User(email="giver@example.com")
        db.add(u)
        db.commit()
        assert payments.is_unlocked(db, s.settings, u) is False                      # a donation never unlocks
        assert payments.counts(db)["orders"].get("low") is None                      # never an under-priced order


def test_a_normal_50_euro_order_still_unlocks_and_mails():
    s = donate_site(payment_required=True)
    r = hook(s, event("cs_buy", 5000, link="plink_buy", intent="pi_buy", email="buyer@example.com"))
    assert r.json() == {"status": "paid"}
    assert len(s.mailer.outbox) == 1 and s.mailer.outbox[0]["to"] == "buyer@example.com"
    with s.factory() as db:
        u = User(email="buyer@example.com")
        db.add(u)
        db.commit()
        assert payments.is_unlocked(db, s.settings, u) is True


def test_a_cheap_order_through_another_link_is_still_low_and_idempotent_deliveries_change_nothing():
    s = donate_site()
    assert hook(s, event("cs_low", 500, link="plink_buy", intent="pi_low")).json() == {"status": "low"}
    assert hook(s, event("cs_d1")).json() == {"status": "donation"}
    assert hook(s, event("cs_d1")).json() == {"status": "donation"}
    with s.factory() as db:
        assert len(db.scalars(select(Payment).where(Payment.order_id == "cs_d1")).all()) == 1
    assert s.mailer.outbox == []


def test_without_a_link_id_nothing_is_a_donation():
    s = Site(stripe_webhook_secret=SECRET_WH, donate_url=DONATE)
    assert hook(s, event("cs_x", 500)).json() == {"status": "low"}


def test_refund_of_a_donation_changes_nothing_else():
    s = donate_site(payment_required=True)
    hook(s, event("cs_d1", 500, intent="pi_d1"))
    hook(s, event("cs_buy", 5000, link="plink_buy", intent="pi_buy", email="buyer@example.com"))
    hook(s, {"type": "charge.refunded", "data": {"object": {"payment_intent": "pi_d1", "refunded": True}}})
    with s.factory() as db:
        st = {p.order_id: p.status for p in db.scalars(select(Payment))}
        assert st["cs_buy"] == "paid" and st["cs_d1"] == "refunded"


def test_donation_rows_follow_the_accounting_rules_blank_email_on_delete():
    s = donate_site()
    c, uid = make_friend(s, "giver@example.com")
    hook(s, event("cs_d1", 500, intent="pi_d1", email="giver@example.com"))
    s.post(c, "/data/delete", {"confirm": "delete"})
    with s.factory() as db:
        row = db.scalar(select(Payment).where(Payment.order_id == "cs_d1"))
        assert row.email == "" and row.status == "donation"
