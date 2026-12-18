"""a12: an invite link opened twice offers one button that mails a sign-in link to the invited address."""
import re
from datetime import timedelta

from sqlalchemy import update

from mailroom_web.models import LoginToken, User, utcnow
from sqlalchemy import select

from .test_invite_link import invite_site, invited, emails


def test_used_invite_page_has_the_address_and_one_button_that_signs_in():
    site = invite_site()
    t = invited(site, "new@example.com")
    c = site.client()
    assert site.post(c, "/auth/welcome", {"token": t}).status_code == 303
    mails = len(site.mailer.outbox)
    c2 = site.client()                                   # the second open, in another browser
    r = c2.get(f"/auth/welcome?token={t}")
    assert r.status_code == 400 and "Log in with the address" not in r.text
    assert 'value="new@example.com"' in r.text and "Email me a sign-in link</button>" in r.text
    assert 'action="/login"' in r.text and "auth/welcome" not in r.text.split('action="/login"')[1].split("</form>")[0]
    r = site.post(c2, "/login", {"email": "new@example.com", "link": "1"})
    assert r.status_code == 200 and len(site.mailer.outbox) == mails + 1
    token = re.search(r"/auth/verify\?token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    assert site.post(c2, "/auth/verify", {"token": token}).status_code == 303
    assert emails(site) == ["new@example.com"]


def test_expired_unused_invite_still_gets_in_through_the_saved_invite():
    site = invite_site()
    t = invited(site, "late@example.com")
    with site.factory() as db:
        db.execute(update(LoginToken).values(expires_at=utcnow() - timedelta(days=1)))
        db.commit()
    c = site.client()
    r = c.get(f"/auth/welcome?token={t}")
    assert r.status_code == 400 and 'value="late@example.com"' in r.text
    site.post(c, "/login", {"email": "late@example.com", "link": "1"})
    token = re.search(r"/auth/verify\?token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    assert site.post(c, "/auth/verify", {"token": token}).status_code == 303
    assert emails(site) == ["late@example.com"]


def test_unknown_invite_link_has_no_address_and_same_wording():
    site = invite_site()
    c = site.client()
    r = c.get("/auth/welcome?token=made-up-token")
    assert r.status_code == 400 and 'value=""' in r.text and "Email me a sign-in link" in r.text


def test_the_page_for_someone_else_never_leaks_an_account():
    # A used link and an expired one read the same: nothing says whether the address has an account.
    site = invite_site()
    t = invited(site, "x@example.com")
    c = site.client()
    site.post(c, "/auth/welcome", {"token": t})
    guest = site.client()
    a = guest.get(f"/auth/welcome?token={t}").text
    with site.factory() as db:
        db.execute(update(LoginToken).values(used_at=None, expires_at=utcnow() - timedelta(days=1)))
        db.execute(User.__table__.delete())
        db.commit()
    b = guest.get(f"/auth/welcome?token={t}").text
    assert a == b
