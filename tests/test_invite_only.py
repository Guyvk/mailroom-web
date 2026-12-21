"""Slice 27: SIGNUP_MODE=invite. A new address needs a valid, unused invite code."""
import re

from sqlalchemy import select, func

from mailroom_web import payments
from mailroom_web.models import InviteCode, User
from tests.conftest import Site


def invite_site(**kw):
    return Site(signup_mode="invite", admin_emails=("boss@example.com",), **kw)


def ask_link(site, c, email, code=None):
    data = {"email": email}
    if code is not None:
        data["invite_code"] = code
    r = site.post(c, "/login", data)
    assert r.status_code == 200 and "Check your email" in r.text
    return re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)


def spend(site, c, token):
    return site.post(c, "/auth/verify", {"token": token})


def users(site):
    with site.factory() as db:
        return db.scalar(select(func.count()).select_from(User))


def new_code(site):
    with site.factory() as db:
        return payments.new_invite_codes(db, 1)[0]


def test_new_address_without_code_gets_invite_only_page_and_no_account():
    site = invite_site()
    c = site.client()
    r = spend(site, c, ask_link(site, c, "new@example.com"))
    assert r.status_code == 200 and "Buy Mailroom" in r.text   # slice 68: a code field, not a dead end
    assert 'name="invite_code"' in r.text and 'href="/buy"' in r.text and "free beta" not in r.text.lower() and users(site) == 0
    assert "mr_session" not in r.headers.get("set-cookie", "")


def test_wrong_code_is_refused_and_creates_nothing():
    site = invite_site()
    c = site.client()
    r = spend(site, c, ask_link(site, c, "new@example.com", "not-a-real-code"))
    assert r.status_code == 200 and 'name="invite_code"' in r.text and users(site) == 0


def test_valid_code_creates_the_account_and_is_used_up():
    site = invite_site()
    code = new_code(site)
    c = site.client()
    r = spend(site, c, ask_link(site, c, "new@example.com", f"  {code} "))
    assert r.status_code == 303
    with site.factory() as db:
        u = db.scalars(select(User)).one()
        ic = db.scalars(select(InviteCode)).one()
        assert ic.used_by_user_id == u.id and ic.used_at is not None
    c2 = site.client()                                   # the same code cannot be used twice
    r = spend(site, c2, ask_link(site, c2, "other@example.com", code))
    assert r.status_code == 200 and users(site) == 1


def test_existing_users_and_admins_are_never_blocked():
    site = invite_site()
    with site.factory() as db:
        db.add(User(email="old@example.com"))
        db.commit()
    for email in ("old@example.com", "boss@example.com"):
        c = site.client()
        assert spend(site, c, ask_link(site, c, email)).status_code == 303
    assert users(site) == 2


def test_login_answer_is_the_same_for_known_and_unknown_addresses():
    site = invite_site()
    with site.factory() as db:
        db.add(User(email="old@example.com"))
        db.commit()
    c = site.client()
    a = site.post(c, "/login", {"email": "old@example.com"})
    b = site.post(c, "/login", {"email": "stranger@example.com"})
    assert a.status_code == b.status_code == 200
    # The page shows the address typed (a11); everything else is the same.
    strip = lambda t, addr: re.sub(r'name="csrf_token" value="[^"]*"', "", t).replace(addr, "ADDR")
    assert strip(a.text, "old@example.com") == strip(b.text, "stranger@example.com")


def test_login_page_is_email_only_with_a_new_here_button():
    # Guy, 18 Nov: the code field on the log-in page confused him. Log in = email only;
    # "New here?" goes to /join, which asks for email + invite code.
    page = invite_site().client().get("/login").text
    assert 'name="invite_code"' not in page
    assert 'name="email"' in page and "New here?" in page and 'href="/join"' in page


def test_join_page_shows_the_invite_field_only_in_invite_mode():
    assert 'name="invite_code"' in invite_site().client().get("/join").text
    assert 'name="invite_code"' not in Site(signup_mode="open").client().get("/join").text


def test_join_form_creates_the_account_with_a_valid_code():
    site = invite_site()
    c = site.client()
    code = new_code(site)
    r = site.post(c, "/login", {"email": "new@example.com", "invite_code": code, "form": "join"})
    assert r.status_code == 200 and "Check your email" in r.text
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    spend(site, c, token)
    assert users(site) == 1


def test_join_form_with_a_bad_address_comes_back_to_the_join_page():
    site = invite_site()
    c = site.client()
    r = site.post(c, "/login", {"email": "not-an-address", "invite_code": "abc", "form": "join"})
    assert r.status_code == 400 and "Start Mailroom" in r.text and 'name="invite_code"' in r.text


def test_signed_in_user_opening_join_goes_home():
    site = invite_site()
    c = site.login("boss@example.com")
    r = c.get("/join", follow_redirects=False)
    assert r.status_code == 303


def test_open_mode_lets_anyone_in():
    site = Site(signup_mode="open")
    site.login("anyone@example.com")
    assert users(site) == 1


def test_code_is_stored_hashed_with_the_link():
    site = invite_site()
    code = new_code(site)
    c = site.client()
    ask_link(site, c, "new@example.com", code)
    from mailroom_web.models import LoginToken
    with site.factory() as db:
        h = db.scalar(select(LoginToken.invite_hash))
    assert h and code not in h


def test_default_is_invite_and_check_lists_the_mode():
    from mailroom_web.config import Settings, load_settings
    assert Settings.signup_mode == "invite"
    from mailroom_web import check
    assert any("SIGNUP_MODE is invite" in n for n in check.check({})[2])
    assert any("SIGNUP_MODE is open" in n for n in check.check({"SIGNUP_MODE": "open"})[2])


def test_a_paying_buyer_is_not_blocked_by_invite_only():
    from mailroom_web.models import Payment
    from mailroom_web.models import utcnow
    site = invite_site()
    with site.factory() as db:
        db.add(Payment(order_id="o1", email="buyer@example.com", status="paid", amount_cents=5000,
                       currency="EUR", created_at=utcnow(), updated_at=utcnow()))
        db.add(Payment(order_id="o2", email="refunded@example.com", status="refunded", amount_cents=5000,
                       currency="EUR", created_at=utcnow(), updated_at=utcnow()))
        db.commit()
    c = site.client()
    assert spend(site, c, ask_link(site, c, "buyer@example.com")).status_code == 303
    c = site.client()
    assert spend(site, c, ask_link(site, c, "refunded@example.com")).status_code == 200
