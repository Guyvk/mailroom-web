"""The invite mail's link signs the invited address in with one click (no form, no second mail)."""
import re
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from mailroom_web import auth
from mailroom_web.models import InviteCode, LoginToken, User, utcnow

from .conftest import Site


def invite_site(**kw):
    return Site(signup_mode="invite", admin_emails=("boss@example.com",), support_email="support@example.com",
                waitlist_auto_invite=True, **kw)


def invited(site, email="new@example.com"):
    """Send an invite through the real route; returns the token in the mail."""
    assert site.client().post("/waitlist/invite", data={"email": email}).status_code == 200
    body = site.mailer.outbox[-1]["body"]
    return re.search(r"/auth/welcome\?token=([\w-]+)", body).group(1)


def emails(site):
    with site.factory() as db:
        return sorted(db.scalars(select(User.email)))


def test_one_click_makes_the_account_and_signs_in_without_a_second_mail():
    site = invite_site()
    t = invited(site)
    c = site.client()
    page = c.get(f"/auth/welcome?token={t}")
    assert page.status_code == 200 and 'id="welcome-auto"' in page.text and "/static/welcome.js" in page.text
    assert emails(site) == []                                  # opening it spends nothing (mail scanners)
    r = site.post(c, "/auth/welcome", {"token": t})
    assert r.status_code == 303 and r.headers["location"] == "/mailboxes/new"
    assert emails(site) == ["new@example.com"] and len(site.mailer.outbox) == 1
    assert c.get("/settings?page=mailboxes").status_code == 200              # really signed in
    with site.factory() as db:
        assert db.scalar(select(InviteCode.used_at)) is not None


def test_admin_invite_link_works_too():
    site = invite_site()
    boss = site.login("boss@example.com")
    assert site.post(boss, "/admin/beta-invite", {"email": "friend@example.com"}).status_code == 303
    t = re.search(r"welcome\?token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    c = site.client()
    assert site.post(c, "/auth/welcome", {"token": t}).status_code == 303
    assert "friend@example.com" in emails(site)


def test_link_works_once_and_clicking_it_again_signed_in_opens_the_app():
    site = invite_site()
    t = invited(site)
    c = site.client()
    site.post(c, "/auth/welcome", {"token": t})
    again = c.get(f"/auth/welcome?token={t}")
    assert again.status_code == 303 and again.headers["location"] == "/"
    other = site.client()
    page = other.get(f"/auth/welcome?token={t}")
    assert page.status_code == 400 and "already used" in page.text and "welcome-auto" not in page.text
    assert site.post(other, "/auth/welcome", {"token": t}).status_code == 400


def test_never_signs_in_an_existing_account():
    site = invite_site()
    t = invited(site)
    site.login("new@example.com")                              # joined by the normal sign-in mail
    c = site.client()
    assert c.get(f"/auth/welcome?token={t}").status_code == 400
    assert site.post(c, "/auth/welcome", {"token": t}).status_code == 400
    assert c.get("/mailboxes").status_code == 303


def test_signed_in_as_someone_else_is_asked_first():
    site = invite_site()
    t = invited(site)
    c = site.login("boss@example.com")
    page = c.get(f"/auth/welcome?token={t}").text
    assert "logged in as boss@example.com" in page and "welcome-auto" not in page and "welcome.js" not in page
    assert site.post(c, "/auth/welcome", {"token": t}).status_code == 303
    assert emails(site) == ["boss@example.com", "new@example.com"]


def test_expired_link_is_refused_but_the_address_can_still_log_in():
    site = invite_site()
    t = invited(site)
    with site.factory() as db:
        db.scalar(select(LoginToken)).expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    c = site.client()
    assert c.get(f"/auth/welcome?token={t}").status_code == 400
    assert site.post(c, "/auth/welcome", {"token": t}).status_code == 400 and emails(site) == []
    site.login("new@example.com")
    assert emails(site) == ["new@example.com"]


@pytest.mark.parametrize("shape", ["{t}", "invite:{t}"])
def test_invite_token_is_no_sign_in_token(shape):
    site = invite_site()
    t = shape.format(t=invited(site))
    assert site.post(site.client(), "/auth/verify", {"token": t}).status_code == 400 and emails(site) == []


def test_sign_in_token_is_no_invite_token_and_junk_is_refused():
    site = invite_site()
    c = site.client()
    site.post(c, "/login", {"email": "a@example.com"})
    t = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    for bad in (t, "", "nope", "x" * 5000):
        assert site.post(c, "/auth/welcome", {"token": bad}).status_code == 400
    assert emails(site) == []


def test_post_needs_csrf():
    site = invite_site()
    t = invited(site)
    assert site.client().post("/auth/welcome", data={"token": t}).status_code == 403 and emails(site) == []


def test_failed_mail_leaves_no_live_link():
    site = invite_site()

    def boom(*a, **k):
        raise OSError("smtp down")
    site.mailer.send = boom
    assert site.client().post("/waitlist/invite", data={"email": "f@example.com"}).status_code == 503
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(LoginToken)) == 0


def test_link_lives_fourteen_days():
    site = invite_site()
    t = invited(site)
    with site.factory() as db:
        assert auth.invite_link_live(db, t, utcnow() + timedelta(days=13))
        assert not auth.invite_link_live(db, t, utcnow() + timedelta(days=15))
