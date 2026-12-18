"""Slice 68: the confirm page asks for the invite code; invites mailed to an address are used by it."""
import re
from datetime import timedelta

from sqlalchemy import select, func

from mailroom_web import auth, payments
from mailroom_web.models import InviteCode, InviteTicket, User, utcnow
from mailroom_web.security import hash_token
from tests.conftest import Site
from tests.test_invite_only import ask_link, invite_site, new_code, spend, users


def ticket_of(r):
    return re.search(r'name="ticket" value="([^"]+)"', r.text).group(1)


def claim(site, c, ticket, code, **kw):
    return site.post(c, "/auth/invite", {"ticket": ticket, "invite_code": code, **kw})


def test_the_three_step_story_with_one_mail():
    site = invite_site()
    c = site.client()
    token = ask_link(site, c, "guy@example.com")                 # Log in, no code
    r = spend(site, c, token)                                    # confirm
    assert r.status_code == 200 and "Create my account" in r.text and users(site) == 0
    code = new_code(site)
    r = claim(site, c, ticket_of(r), code)
    assert r.status_code == 303 and r.headers["location"] == "/start?first=1"
    assert "mr_session" in r.headers.get("set-cookie", "")
    assert users(site) == 1 and len(site.mailer.outbox) == 1
    with site.factory() as db:
        assert db.scalar(select(InviteCode.used_at)) is not None


def test_wrong_code_then_right_code_and_used_code():
    site = invite_site()
    c = site.client()
    r = spend(site, c, ask_link(site, c, "a@example.com"))
    t = ticket_of(r)
    r = claim(site, c, t, "nope")
    assert r.status_code == 400 and "did not work" in r.text and ticket_of(r) == t and users(site) == 0
    code = new_code(site)
    assert claim(site, c, t, code).status_code == 303
    assert claim(site, c, t, code).status_code == 400            # ticket spent
    c2 = site.client()
    r2 = spend(site, c2, ask_link(site, c2, "b@example.com"))
    r2 = claim(site, c2, ticket_of(r2), code)                    # code already used
    assert r2.status_code == 400 and users(site) == 1


def test_attempts_are_capped_per_ticket():
    site = invite_site()
    c = site.client()
    t = ticket_of(spend(site, c, ask_link(site, c, "a@example.com")))
    for _ in range(auth.TICKET_MAX_ATTEMPTS):
        assert claim(site, c, t, "bad").status_code == 400
    code = new_code(site)
    r = claim(site, c, t, code)
    assert r.status_code == 400 and users(site) == 0 and "Too many" in r.text
    assert 'name="ticket"' not in r.text


def test_expired_ticket_and_no_ticket():
    site = invite_site()
    c = site.client()
    t = ticket_of(spend(site, c, ask_link(site, c, "a@example.com")))
    with site.factory() as db:
        db.execute(InviteTicket.__table__.update().values(expires_at=utcnow() - timedelta(minutes=1)))
        db.commit()
    assert claim(site, c, t, new_code(site)).status_code == 400 and users(site) == 0
    assert claim(site, c, "", "x").status_code == 400
    assert claim(site, c, "made-up", "x").status_code == 400


def test_ticket_is_stored_hashed_and_for_its_own_address_only():
    site = invite_site()
    c = site.client()
    t = ticket_of(spend(site, c, ask_link(site, c, "x@example.com")))
    with site.factory() as db:
        row = db.scalar(select(InviteTicket))
        assert row.token_hash == hash_token(t) and t not in (row.token_hash, row.email)
    # no field can name another address
    r = claim(site, c, t, new_code(site), email="y@example.com")
    assert r.status_code == 303
    with site.factory() as db:
        assert [u.email for u in db.scalars(select(User))] == ["x@example.com"]


def test_next_path_is_kept_and_open_redirect_refused():
    site = invite_site()
    c = site.client()
    r = site.post(c, "/login", {"email": "n@example.com", "next": "/contacts"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    r = site.post(c, "/auth/verify", {"token": token, "next": "/contacts"})
    assert 'name="next" value="/contacts"' in r.text
    ok = claim(site, c, ticket_of(r), new_code(site), next="/contacts")
    assert ok.headers["location"] == "/contacts"
    c2 = site.client()
    r = spend(site, c2, ask_link(site, c2, "o@example.com"))
    ok = claim(site, c2, ticket_of(r), new_code(site), next="//evil.example")
    assert ok.status_code == 303 and "evil" not in ok.headers["location"]


def test_post_invite_needs_csrf():
    site = invite_site()
    c = site.client()
    t = ticket_of(spend(site, c, ask_link(site, c, "a@example.com")))
    r = c.post("/auth/invite", data={"ticket": t, "invite_code": "x"})
    assert r.status_code in (400, 403)


def test_invite_mailed_to_an_address_is_used_when_it_logs_in():
    site = invite_site()
    with site.factory() as db:
        payments.new_invite_codes(db, 1, email="Guy@Example.com")
    c = site.client()
    r = spend(site, c, ask_link(site, c, "guy@example.com"))     # Log in, no code typed
    assert r.status_code == 303 and users(site) == 1 and len(site.mailer.outbox) == 1


def test_invite_for_x_is_not_usable_by_y():
    site = invite_site()
    with site.factory() as db:
        code = payments.new_invite_codes(db, 1, email="x@example.com")[0]
    c = site.client()
    assert spend(site, c, ask_link(site, c, "y@example.com")).status_code == 200 and users(site) == 0
    r = spend(site, c, ask_link(site, c, "y@example.com", code))  # typing X's code with Y's address
    assert r.status_code == 200 and users(site) == 0
    r = claim(site, c, ticket_of(r), code)
    assert r.status_code == 400 and users(site) == 0
    c2 = site.client()
    assert spend(site, c2, ask_link(site, c2, "x@example.com")).status_code == 303


def test_addressed_invite_is_used_on_the_ticket_page_without_typing():
    site = invite_site()
    c = site.client()
    t = ticket_of(spend(site, c, ask_link(site, c, "late@example.com")))
    with site.factory() as db:
        payments.new_invite_codes(db, 1, email="late@example.com")
    assert claim(site, c, t, "").status_code == 303 and users(site) == 1


def test_admin_beta_invite_stores_the_address_hashed_and_mail_has_the_one_click_link():
    site = invite_site()
    code = "abc123"
    from mailroom_web import beta
    link = "http://testserver/auth/welcome?token=t0k"
    _s, body = beta.invite_mail(site.settings, code, link)
    assert link in body and "log in with this address" in body and code in body
    assert "phone" not in body.lower()
    with site.factory() as db:
        c = payments.new_invite_codes(db, 1, email=" Z@Example.com ")[0]
        row = db.scalar(select(InviteCode).where(InviteCode.code_hash == hash_token(c)))
        assert row.invited_email_hash == hash_token("z@example.com")


def test_admins_and_buyers_are_unchanged():
    site = invite_site()
    c = site.client()
    assert spend(site, c, ask_link(site, c, "boss@example.com")).status_code == 303
    assert users(site) == 1


def test_open_mode_unchanged():
    site = Site(signup_mode="open")
    c = site.client()
    assert spend(site, c, ask_link(site, c, "any@example.com")).status_code == 303


def test_purge_tickets_deletes_old_only():
    site = invite_site()
    c = site.client()
    spend(site, c, ask_link(site, c, "a@example.com"))
    with site.factory() as db:
        assert auth.purge_tickets(db, utcnow()) == 0
        assert auth.purge_tickets(db, utcnow() + timedelta(days=3)) == 1


# --- Google path (slice 68, D): same rules as the email link -------------------------------------
def test_google_without_code_shows_the_code_field_then_signs_in():
    from tests.test_googlelogin import mk, start
    site, _ = mk(signup_mode="invite")
    c = site.client()
    _, state, _ = start(site, c)
    r = c.get(f"/login/google/callback?code=x&state={state}")
    assert r.status_code == 200 and users(site) == 0 and not site.mailer.outbox
    code = new_code(site)
    ok = claim(site, c, ticket_of(r), code)
    assert ok.status_code == 303 and users(site) == 1
    with site.factory() as db:
        assert db.scalar(select(User.email)) == "ann@example.com"


def test_google_uses_an_invite_mailed_to_that_google_address():
    from tests.test_googlelogin import mk, start
    site, _ = mk(signup_mode="invite")
    with site.factory() as db:
        payments.new_invite_codes(db, 1, email="ann@example.com")
    c = site.client()
    _, state, _ = start(site, c)
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 303
    assert users(site) == 1


def test_google_does_not_use_an_invite_for_another_address():
    from tests.test_googlelogin import mk, start
    site, _ = mk(signup_mode="invite")
    with site.factory() as db:
        payments.new_invite_codes(db, 1, email="someone.else@example.com")
    c = site.client()
    _, state, _ = start(site, c)
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 200
    assert users(site) == 0


def test_addressed_invite_cannot_be_spent_by_another_account_on_unlock():
    site = invite_site()
    with site.factory() as db:
        code = payments.new_invite_codes(db, 1, email="alice@example.com")[0]
        bob = User(email="bob@example.com")
        alice = User(email="alice@example.com")
        db.add_all([bob, alice])
        db.commit()
        assert payments.redeem(db, bob, code) is False
        assert payments.redeem(db, alice, code) is True


def test_ticket_does_not_sign_in_an_existing_account():
    site = invite_site()
    c = site.client()
    t = ticket_of(spend(site, c, ask_link(site, c, "a@example.com")))
    with site.factory() as db:
        db.add(User(email="a@example.com"))
        db.commit()
    r = claim(site, c, t, new_code(site))
    assert r.status_code == 400 and "mr_session" not in r.headers.get("set-cookie", "")
