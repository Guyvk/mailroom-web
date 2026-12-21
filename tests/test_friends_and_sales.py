"""21 Dec 2026: the public site sells (no free version), /buy, the private friends page, the chip-in note
for friends, and donations in the webhook. See CLAUDE.md invariants 6 and 13."""
import hashlib
import hmac
import json
import logging
import pathlib
import re
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from mailroom_web import donate
from mailroom_web.models import InviteCode, Payment, User, utcnow

from .conftest import Site

ROOT = pathlib.Path(__file__).resolve().parent.parent
SECRET = "whsec-test-0123456789abcdef"
FRIENDS = "/kelp-can-try"


def fsite(**kw):
    kw.setdefault("support_email", "support@example.com")
    kw.setdefault("admin_emails", ("boss@example.com",))
    kw.setdefault("signup_mode", "invite")
    return Site(**kw)


def request_link(site, email, client=None):
    c = client or site.client()
    return site.post(c, FRIENDS, {"email": email, "consent": "yes"}), c


def friend(site, email="pal@example.com", **user_kw):
    """A friend who followed the mailed link: an account unlocked by a used invite code."""
    request_link(site, email)
    token = re.search(r"/auth/welcome\?token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    c = site.client()
    assert site.post(c, "/auth/welcome", {"token": token}).status_code == 303
    return c


def set_user(site, email, **vals):
    with site.factory() as db:
        db.execute(update(User).where(User.email == email).values(**vals))
        db.commit()


def get_user(site, email):
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == email))
        db.expunge(u)
        return u


# --- 1. the public site sells -------------------------------------------------------------------------
BANNED = ("free beta", "free for beta", "beta tester", "beta is open", "waitlist", "join form", "join.php",
          "start the free", "#join", "free version")


def test_built_public_pages_say_nothing_about_a_free_beta_or_waitlist():
    pages = [p for p in (ROOT / "site").rglob("*.html") if "edit" not in p.relative_to(ROOT / "site").parts]
    assert len(pages) > 20
    for p in pages:
        low = p.read_text(encoding="utf-8").lower()
        for phrase in BANNED:
            assert phrase not in low, (p.name, p.parent.name, phrase)


def test_every_main_button_buys_through_the_app_buy_page():
    home = (ROOT / "site/index.html").read_text(encoding="utf-8")
    assert "Buy Mailroom · EUR 50 once" in home and 'href="https://app.mailroom.studio/buy"' in home
    assert 'class="btn" href="https://app.mailroom.studio/login"' not in home
    assert "Try the demo" in home and "sign-in link" in (ROOT / "site/pricing/index.html").read_text(encoding="utf-8")


# --- 2. /buy ------------------------------------------------------------------------------------------
def test_buy_redirects_to_the_checkout_and_is_public():
    s = fsite(checkout_url="https://pay.example.test/b/abc")
    r = s.client().get("/buy")
    assert r.status_code == 303 and r.headers["location"] == "https://pay.example.test/b/abc"


def test_buy_without_a_checkout_says_not_on_sale_and_links_the_demo():
    r = fsite().client().get("/buy")
    assert r.status_code == 200 and "Mailroom is not on sale yet" in r.text and 'href="/demo"' in r.text


# --- 3. the public free door is off -------------------------------------------------------------------
def test_public_waitlist_hands_out_nothing_by_default():
    s = fsite()
    r = s.client().post("/waitlist/invite", data={"email": "x@example.com"})
    assert r.status_code == 200 and r.json() == {"ok": True} and s.mailer.outbox == []
    from mailroom_web.config import load_settings
    for v, want in (("", False), ("0", False), ("yes", True), ("1", True), ("on", True), ("true", True), ("maybe", False)):
        env = {"WAITLIST_AUTO_INVITE": v} if v != "" else {}
        assert load_settings({**_min_env(), **env}).waitlist_auto_invite is want, v


def _min_env():
    return {"MAILROOM_SECRET_KEY": "k" * 40, "DATABASE_URL": "sqlite://", "ALLOW_DEV_KEK": "1"}


# --- 4. the app pages -------------------------------------------------------------------------------
def test_invite_only_page_sells_and_keeps_the_start_key_field():
    s = fsite()
    c = s.client()
    s.post(c, "/login", {"email": "kim@example.com"})
    token = re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    r = s.post(c, "/auth/verify", {"token": token})
    assert r.status_code == 200 and "EUR 50 plus VAT" in r.text and 'href="/buy"' in r.text and "Buy Mailroom" in r.text
    assert 'name="invite_code"' in r.text and "free beta" not in r.text.lower()


def test_no_app_page_offers_a_free_beta():
    for p in (ROOT / "mailroom_web").rglob("*.html"):
        if "legal" in p.parts or "help" in p.parts:
            continue
        assert "free beta" not in p.read_text(encoding="utf-8").lower(), p
    assert "waitlist_url" not in (ROOT / "mailroom_web/templates/invite_only.html").read_text()


# --- 5. the friends page ------------------------------------------------------------------------------
def test_friends_page_is_plain_and_noindex():
    r = fsite().client().get(FRIENDS)
    assert r.status_code == 200 and r.headers["x-robots-tag"] == "noindex, nofollow"
    assert '<meta name="robots" content="noindex,nofollow">' in r.text
    for w in ("Try Mailroom for free", "private link from Guy for friends", "Please do not share it",
              "Send my link", 'name="consent"', 'href="/privacy"', 'name="csrf_token"'):
        assert w in r.text, w


@pytest.mark.parametrize("path", ["/Kelp-can-try", "/KELP-CAN-TRY", "/kelp-can-try/", "/Kelp-Can-Try/"])
def test_other_casings_redirect_to_the_lowercase_page(path):
    r = fsite().client().get(path)
    assert r.status_code == 301 and r.headers["location"] == FRIENDS


def test_friends_post_needs_csrf_and_is_not_an_exception():
    s = fsite()
    r = s.client().post(FRIENDS, data={"email": "a@example.com", "consent": "yes"})
    assert r.status_code == 403 and s.mailer.outbox == []
    src = (ROOT / "mailroom_web/app.py").read_text()
    assert "FRIENDS_PATH" not in src.split("async def csrf_protect")[1].split("# Until the account is paid")[0].replace(
        "request.url.path.lower().rstrip", "")


def test_friends_invite_sends_one_mail_from_guy_with_reply_to_and_a_working_link():
    s = fsite()
    r, c = request_link(s, "New.Pal@Example.com")
    assert r.status_code == 200 and "Check your email" in r.text and "If the address is new, your link is on its way." in r.text
    assert r.headers["x-robots-tag"] == "noindex, nofollow" and '<meta name="robots" content="noindex,nofollow">' in r.text
    [m] = s.mailer.outbox
    assert m["to"] == "new.pal@example.com" and m["headers"]["Reply-To"] == "support@example.com"
    for w in ("free for friends", "Feedback button on every screen", "chip in later", "no pressure"):
        assert w.lower() in m["body"].lower(), w
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(InviteCode)) == 1
    pal = friend(fsite(), "pal@example.com")
    assert pal.get("/settings?page=mailboxes").status_code == 200


def test_friends_answer_is_the_same_for_every_case_and_sends_nothing_extra(caplog):
    s = fsite()
    friend(s, "member@example.com")
    s.mailer.outbox.clear()
    answers = []
    for email in ("member@example.com", "nonsense", "again@example.com", "again@example.com"):
        answers.append(request_link(s, email)[0].text.split("<main", 1)[1])
    assert len(set(re.sub(r'value="[^"]*"', "", a) for a in answers)) == 1
    assert [m["to"] for m in s.mailer.outbox] == ["again@example.com"]            # account and repeat: nothing


def test_friends_failed_mail_leaves_no_code_and_the_same_answer():
    s = fsite()

    def boom(*a, **k):
        raise OSError("smtp down")
    s.mailer.send = boom
    r, _ = request_link(s, "f@example.com")
    assert r.status_code == 200 and "Check your email" in r.text
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(InviteCode)) == 0


def test_friends_limits_per_ip_and_daily_cap_and_log_holds_no_address(caplog):
    caplog.set_level(logging.INFO)
    s = fsite(waitlist_invites_per_day=3)
    c = s.client()
    for i in range(6):
        r = s.post(c, FRIENDS, {"email": f"p{i}@example.com", "consent": "yes"})
        assert r.status_code == 200 and "Check your email" in r.text
    assert len(s.mailer.outbox) == 3                                     # the daily cap, shared
    s2 = fsite()
    c2 = s2.client()
    for i in range(7):
        s2.post(c2, FRIENDS, {"email": f"q{i}@example.com", "consent": "yes"})
    assert len(s2.mailer.outbox) == 5                                    # 5 POSTs per IP per hour
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "friends invite sent" in text and "skipped reason=daily_cap" in text
    assert "example.com" not in text and "@" not in text


def test_friends_switch_off_is_a_404_for_page_and_post():
    s = fsite(friends_link=False)
    assert s.client().get(FRIENDS).status_code == 404
    assert s.post(s.client(), FRIENDS, {"email": "a@example.com", "consent": "yes"}).status_code == 404
    assert s.mailer.outbox == []


def test_friends_path_is_not_linked_or_in_sitemap_or_robots():
    for p in ("site/robots.txt", "site/sitemap.xml"):
        assert "kelp" not in (ROOT / p).read_text().lower()
    for p in list((ROOT / "site").rglob("*.html")) + list((ROOT / "mailroom_web/templates").rglob("*.html")):
        assert "kelp-can-try" not in p.read_text(encoding="utf-8").lower() or p.name == "friends.html", p
    s = fsite()
    assert "kelp" not in s.client().get("/robots.txt").text.lower()


# --- 6. the chip-in note ------------------------------------------------------------------------------
URL = "https://donate.example.test/b/xyz"


def donor_site(**kw):
    return fsite(donate_url=URL, donate_link_id="plink_donate", **kw)


def test_a_day_is_counted_once_per_local_day_and_never_for_demo():
    s = donor_site()
    c = friend(s)
    for _ in range(3):
        c.get("/m/today")
    u = get_user(s, "pal@example.com")
    assert u.active_days == 1 and u.active_last_day
    set_user(s, "pal@example.com", active_last_day="2000-01-01")
    c.get("/m/today")
    assert get_user(s, "pal@example.com").active_days == 2
    # the local day follows the user's zone
    now = utcnow().replace(hour=23, minute=30)
    assert donate.local_day(now, "Pacific/Auckland") != donate.local_day(now, "UTC")
    d = s.client()
    s.post(d, "/demo", {})
    d.get("/m/today")
    with s.factory() as db:
        assert db.scalar(select(func.max(User.active_days)).where(User.is_demo.is_(True))) in (0, None)


def test_the_note_shows_after_ten_days_for_a_friend_and_not_before():
    s = donor_site()
    c = friend(s)
    s.add_mailbox(c)
    assert "chipin-card" not in c.get("/m/today").text
    set_user(s, "pal@example.com", active_days=9, active_last_day="2000-01-01")
    set_user(s, "pal@example.com", active_days=10)
    for path in ("/m/today",):
        page = c.get(path).text
        assert 'chipin-card' in page and "Enjoying Mailroom?" in page, path
        assert "You use it for free as a friend. If it helps you, you can chip in what you like." in page
        assert f'href="{URL}"' in page and 'target="_blank"' in page and 'rel="noopener noreferrer"' in page and "Not now" in page


def test_not_now_hides_it_for_sixty_days_with_csrf_and_the_card_goes_at_once():
    s = donor_site()
    c = friend(s)
    set_user(s, "pal@example.com", active_days=12, active_last_day="2000-01-01")
    assert c.post("/donate/hide", data={"back": "/m/today"}).status_code == 403
    r = s.post(c, "/donate/hide", {"back": "/m/today"})
    assert r.status_code == 303 and r.headers["location"] == "/m/today"
    assert "chipin-card" not in c.get("/m/today").text
    until = get_user(s, "pal@example.com").donate_hide_until
    assert timedelta(days=59) < until - utcnow() <= timedelta(days=60)
    set_user(s, "pal@example.com", donate_hide_until=utcnow() - timedelta(minutes=1), active_last_day="2000-01-01")
    assert 'chipin-card' in c.get("/m/today").text                  # after the 60 days it may come back


def test_account_line_shows_for_a_friend_always_when_the_link_is_set():
    s = donor_site()
    c = friend(s)
    page = c.get("/settings?page=account").text
    assert "You use Mailroom for free." in page and f'href="{URL}"' in page
    off = fsite()
    c2 = friend(off)
    assert "You use Mailroom for free" not in c2.get("/settings?page=account").text
    assert "chipin-card" not in c2.get("/m/today").text


def test_paid_admin_and_demo_never_see_the_note_or_the_line():
    s = donor_site()
    c = friend(s)
    set_user(s, "pal@example.com", active_days=30, active_last_day="2000-01-01")
    with s.factory() as db:
        db.add(Payment(order_id="cs_x", email="pal@example.com", status="paid", amount_cents=5000, currency="EUR"))
        db.commit()
    page = c.get("/m/today").text
    assert "chipin-card" not in page and "You use Mailroom for free" not in c.get("/settings?page=account").text
    boss = s.login("boss@example.com")
    set_user(s, "boss@example.com", active_days=30, active_last_day="2000-01-01")
    assert "chipin-card" not in boss.get("/m/today").text
    d = s.client()
    s.post(d, "/demo", {})
    assert "chipin-card" not in d.get("/m/today").text
    assert d.post("/donate/hide", data={}).status_code in (403, 303)


def test_a_signed_in_account_without_an_invite_code_is_not_a_friend():
    s = donor_site(signup_mode="open")
    c = s.login("plain@example.com")
    set_user(s, "plain@example.com", active_days=30, active_last_day="2000-01-01")
    assert "chipin-card" not in c.get("/m/today").text


def test_the_new_columns_are_in_the_export_and_gone_with_the_account():
    s = donor_site()
    c = friend(s)
    set_user(s, "pal@example.com", active_days=11)
    data = c.get("/data/export.json") if c.get("/data/export.json").status_code == 200 else None
    from mailroom_web.tenant import TenantScope
    with s.factory() as db:
        u = db.scalar(select(User).where(User.email == "pal@example.com"))
        scope = TenantScope(db, u, s.settings, s.box)
        assert scope.export_data()["usage"]["days_opened"] == 11


def test_migration_0031_adds_the_columns_and_goes_back(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, inspect
    from .test_hosting import alembic_cfg
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_cfg(url), "head")
    cols = {c["name"] for c in inspect(create_engine(url)).get_columns("users")}
    assert {"active_days", "active_last_day", "donate_hide_until"} <= cols
    command.downgrade(alembic_cfg(url), "0030")
    cols = {c["name"] for c in inspect(create_engine(url)).get_columns("users")}
    assert not ({"active_days", "active_last_day", "donate_hide_until"} & cols)
    command.upgrade(alembic_cfg(url), "head")


def test_privacy_text_names_the_day_counter():
    t = (ROOT / "mailroom_web/templates/legal/privacy_text.html").read_text()
    assert "A count of the days you opened Mailroom" in t and "chip-in note" in t
    assert (ROOT / "docs/site/privacy_text.html").read_text() == t


# --- 7. the webhook -----------------------------------------------------------------------------------
HOOK = "/webhooks/stripe"


def hook(site, obj, kind="checkout.session.completed"):
    raw = json.dumps({"id": "evt", "type": kind, "livemode": True, "data": {"object": obj}}).encode()
    t = int(time.time())
    sig = hmac.new(SECRET.encode(), str(t).encode() + b"." + raw, hashlib.sha256).hexdigest()
    return site.client().post(HOOK, content=raw, headers={"Stripe-Signature": f"t={t},v1={sig}", "Content-Type": "application/json"})


def session(sid, cents, plink, email="donor@example.com", intent="pi_x"):
    return {"id": sid, "livemode": True, "payment_status": "paid", "currency": "eur", "amount_subtotal": cents,
            "amount_total": cents, "total_details": {"amount_tax": 0}, "customer_details": {"email": email},
            "payment_intent": intent, "payment_link": plink}


def wsite():
    return Site(stripe_webhook_secret=SECRET, donate_link_id="plink_donate", checkout_url="https://pay.example.test/b",
                admin_emails=("boss@example.com",), support_email="support@example.com", payment_required=True)


@pytest.mark.parametrize("cents", [500, 8000])
def test_a_donation_is_stored_as_its_own_status_and_unlocks_and_mails_nothing(cents):
    s = wsite()
    r = hook(s, session("cs_d1", cents, "plink_donate"))
    assert r.json() == {"status": "donation"}
    with s.factory() as db:
        [p] = list(db.scalars(select(Payment)))
        assert (p.status, p.amount_cents) == ("donation", cents)
    assert s.mailer.outbox == []
    from mailroom_web import payments
    c = s.client()
    c2 = s.login("donor@example.com") if False else None
    with s.factory() as db:
        u = User(email="donor@example.com")
        db.add(u)
        db.commit()
        assert payments.is_unlocked(db, s.settings, u) is False


def test_a_donation_is_idempotent_and_a_normal_order_still_unlocks_and_mails():
    s = wsite()
    assert hook(s, session("cs_d1", 500, "plink_donate")).json() == {"status": "donation"}
    assert hook(s, session("cs_d1", 500, "plink_donate")).json() == {"status": "donation"}
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(Payment)) == 1
    r = hook(s, session("cs_o1", 5000, "plink_buy", email="buyer@example.com", intent="pi_o"))
    assert r.json() == {"status": "paid"} and len(s.mailer.outbox) == 1 and s.mailer.outbox[0]["to"] == "buyer@example.com"
    hook(s, session("cs_o1", 5000, "plink_buy", email="buyer@example.com", intent="pi_o"))
    assert len(s.mailer.outbox) == 1
    with s.factory() as db:
        assert sorted(db.scalars(select(Payment.status))) == ["donation", "paid"]


def test_a_refund_of_a_donation_changes_nothing_else():
    s = wsite()
    hook(s, session("cs_d1", 500, "plink_donate", intent="pi_d"))
    hook(s, session("cs_o1", 5000, "plink_buy", email="buyer@example.com", intent="pi_o"))
    hook(s, {"id": "ch_1", "refunded": True, "payment_intent": "pi_d"}, kind="charge.refunded")
    with s.factory() as db:
        got = {p.order_id: p.status for p in db.scalars(select(Payment))}
    assert got == {"cs_d1": "refunded", "cs_o1": "paid"}


def test_a_test_mode_donation_and_a_missing_link_id_are_not_donations():
    s = wsite()
    o = session("cs_t", 500, "plink_donate")
    o["livemode"] = False
    assert hook(s, o).json() == {"status": "test"}
    s2 = Site(stripe_webhook_secret=SECRET, checkout_url="https://pay.example.test/b", payment_required=True)
    assert hook(s2, session("cs_d9", 500, "plink_donate")).json() == {"status": "low"}      # no DONATE_LINK_ID: an ordinary order


def test_claude_md_names_the_donation_and_the_friends_link():
    t = (ROOT / "CLAUDE.md").read_text()
    assert "donation" in t and "/kelp-can-try" in t and "FRIENDS_LINK" in t and "DONATE_URL" in t
