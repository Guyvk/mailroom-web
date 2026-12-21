"""21 Dec 2026: /buy, the private friends link /kelp-can-try, and the invite-only page that now says Mailroom is bought once."""
import logging
import re

from sqlalchemy import func, select

from mailroom_web import beta, payments
from mailroom_web.models import InviteCode

from .conftest import Site

PAGE_TEXT = "This is a private link from Guy for friends. Please do not share it."
ANSWER = "Check your email. If the address is new, your link is on its way."


def friends_site(**kw):
    return Site(admin_emails=("boss@example.com",), support_email="support@example.com", **kw)


def send(s, c, email="Friend@Example.com", consent="yes"):
    data = {"email": email}
    if consent:
        data["consent"] = consent
    return s.post(c, "/kelp-can-try", data)


# --- /buy -----------------------------------------------------------------------------------------
def test_buy_redirects_to_the_checkout_link_with_no_login():
    s = Site(checkout_url="https://buy.stripe.com/test_abc")
    r = s.client().get("/buy")
    assert r.status_code == 303 and r.headers["location"] == "https://buy.stripe.com/test_abc"


def test_buy_without_a_checkout_link_says_it_is_not_on_sale_and_offers_the_demo():
    s = Site()
    r = s.client().get("/buy")
    assert r.status_code == 200 and "Mailroom is not on sale yet" in r.text and 'href="/demo"' in r.text


def test_the_demo_button_and_the_invite_only_page_say_buy():
    s = Site(signup_mode="invite")
    page = s.client().get("/join").text
    assert 'href="/buy"' in page and "free beta" not in page.lower() and "waitlist" not in page.lower()
    demo = s.client()
    demo.get("/demo")
    r = demo.post("/demo", data={"csrf_token": s.csrf(demo)})
    home = demo.get("/m/today", follow_redirects=True).text if r.status_code in (200, 303) else ""
    assert "Start the free beta" not in home


def test_invite_only_page_has_a_buy_button_and_keeps_the_start_key_field():
    s = Site(signup_mode="invite")
    c = s.client()
    r = s.post(c, "/login", {"email": "new@example.com", "link": "1"})
    token = re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    page = c.get(f"/auth/verify?token={token}")
    r = s.post(c, "/auth/verify", {"token": token})
    assert r.status_code == 200 and 'name="invite_code"' in r.text            # a start key can still be typed
    assert "bought once" in r.text and "EUR 50 plus VAT" in r.text and 'href="/buy"' in r.text
    assert "free beta" not in r.text.lower() and "mailroom.studio/#join" not in r.text


# --- the friends link -----------------------------------------------------------------------------------
def test_page_is_private_noindex_and_not_listed_anywhere():
    s = friends_site()
    r = s.client().get("/kelp-can-try")
    assert r.status_code == 200 and PAGE_TEXT in r.text and "Try Mailroom for free" in r.text
    assert '<meta name="robots" content="noindex, nofollow">' in r.text and r.headers["x-robots-tag"] == "noindex, nofollow"
    assert 'name="consent"' in r.text and "Send my link" in r.text and 'href="/privacy"' in r.text
    assert "kelp-can-try" not in s.client().get("/login").text.lower()
    assert "kelp" not in s.client().get("/robots.txt").text.lower()


def test_other_casings_and_a_trailing_slash_redirect_with_301():
    s = friends_site()
    c = s.client()
    for path in ("/Kelp-can-try", "/KELP-CAN-TRY", "/kelp-can-try/", "/Kelp-Can-Try/"):
        r = c.get(path)
        assert r.status_code == 301 and r.headers["location"] == "/kelp-can-try", path
    assert c.get("/kelp-can-try-more").status_code == 404


def test_the_switch_turns_the_page_into_a_404():
    s = friends_site(friends_link=False)
    c = s.client()
    assert c.get("/kelp-can-try").status_code == 404 and c.get("/Kelp-can-try").status_code == 404
    assert s.post(c, "/kelp-can-try", {"email": "a@example.com", "consent": "yes"}).status_code == 404
    assert s.mailer.outbox == []


def test_post_needs_csrf_like_every_form():
    s = friends_site()
    c = s.client()
    c.get("/kelp-can-try")
    r = c.post("/kelp-can-try", data={"email": "a@example.com", "consent": "yes"})
    assert r.status_code == 403 and s.mailer.outbox == []


def test_friend_gets_one_working_invite_from_guy():
    s = friends_site()
    c = s.client()
    r = send(s, c)
    assert r.status_code == 200 and ANSWER in r.text and r.headers["x-robots-tag"] == "noindex, nofollow"
    assert '<meta name="robots" content="noindex, nofollow">' in r.text
    [m] = s.mailer.outbox
    assert m["to"] == "friend@example.com" and "/auth/welcome?token=" in m["body"]
    assert "free for friends" in m["body"] and "Feedback button on every screen" in m["body"] and "chip in later" in m["body"]
    assert m["headers"]["Reply-To"] == "support@example.com"
    code = re.search(r"start key: (\S+)", m["body"]).group(1)
    from mailroom_web.models import User
    with s.factory() as db:
        u = User(email="friend@example.com")
        db.add(u)
        db.commit()
        assert payments.redeem(db, u, code) is True


def test_the_answer_is_the_same_for_account_repeat_bad_address_and_mail_failure():
    s = friends_site()
    c = s.client()
    answers = []
    answers.append(send(s, c, "a@example.com").text)
    answers.append(send(s, c, "a@example.com").text)                  # invited before
    s.login("member@example.com")
    answers.append(send(s, c, "member@example.com").text)             # has an account
    answers.append(send(s, c, "nonsense").text)                       # not an address

    def boom(*a, **k):
        raise OSError("smtp down")
    s.mailer.send = boom
    answers.append(send(s, c, "f@example.com").text)                  # mail fails
    assert all(ANSWER in a for a in answers)
    stripped = [re.sub(r'name="csrf_token" value="[^"]*"', "", a) for a in answers]
    assert len(set(stripped)) == 1
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(InviteCode).where(InviteCode.used_by_user_id.is_(None))) == 1   # only a@'s; f@'s was discarded


def test_unticked_box_is_refused_and_sends_nothing():
    s = friends_site()
    r = send(s, s.client(), consent="")
    assert r.status_code == 400 and s.mailer.outbox == []


def test_five_posts_per_ip_per_hour_and_the_shared_daily_cap():
    s = friends_site()
    c = s.client()
    for i in range(7):
        send(s, c, f"p{i}@example.com")
    assert len(s.mailer.outbox) == beta.FRIENDS_IP_PER_HOUR == 5
    s2 = friends_site(waitlist_invites_per_day=2)
    for i in range(4):
        send(s2, s2.client(), f"q{i}@example.com")           # new client, ip is the same test host: cap by the day
    assert len(s2.mailer.outbox) == 2


def test_it_works_whether_or_not_the_public_waitlist_is_on_and_it_does_not_open_that_door():
    s = friends_site()
    s.client().post("/waitlist/invite", data={"email": "pub@example.com"})
    assert s.mailer.outbox == []
    send(s, s.client(), "fr@example.com")
    assert len(s.mailer.outbox) == 1


def test_no_address_in_any_log(caplog):
    s = friends_site()
    c = s.client()
    with caplog.at_level(logging.DEBUG):
        send(s, c, "secret.person@example.com")
        send(s, c, "secret.person@example.com")
        send(s, c, "bad address")
    assert "secret.person" not in caplog.text and "example.com" not in caplog.text
    assert "friends invite sent" in caplog.text and "friends invite skipped reason=already_invited" in caplog.text
