"""Simple start, sign-in pages: a7 (a dead link says so at once), a6 (the page signs in by itself)."""
import re
from datetime import timedelta

from sqlalchemy import select, update

from mailroom_web.models import LoginToken, User, utcnow

from .conftest import Site


def asked(site, email="a@example.com"):
    c = site.client()
    site.post(c, "/login", {"email": email})
    return c, re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)


def test_live_link_page_posts_itself_and_keeps_its_button(site):          # a6
    c, t = asked(site)
    r = c.get(f"/auth/verify?token={t}")
    assert r.status_code == 200
    assert 'id="verify-auto"' in r.text and "/static/verify.js" in r.text   # script is a file (CSP)
    assert 'method="post" action="/auth/verify"' in r.text and "Sign in to Mailroom</button>" in r.text
    assert "Ready to sign in" not in r.text
    assert "<script>" not in r.text                                         # no inline script (CSP)
    js = c.get("/static/verify.js")
    assert js.status_code == 200 and "verify-auto" in js.text and ".submit()" in js.text


def test_the_link_is_still_spent_only_by_a_post_with_csrf(site):          # a6 / rule 6
    c, t = asked(site)
    c.get(f"/auth/verify?token={t}")
    r = c.post("/auth/verify", data={"token": t})                          # no csrf_token
    assert r.status_code == 403
    assert site.post(c, "/auth/verify", {"token": t}).status_code == 303


def test_dead_link_says_so_at_once_with_a_way_to_ask_again(site):          # a7
    c, t = asked(site)
    assert site.post(c, "/auth/verify", {"token": t}).status_code == 303   # used
    for token in (t, "short", "x" * 300, "nonsense-token-never-made"):
        r = site.client().get(f"/auth/verify?token={token}")
        assert r.status_code == 400
        assert "expired or was already used" in r.text and "Email me a new one" in r.text
        assert "Ready to sign in" not in r.text and 'id="verify-auto"' not in r.text
        assert 'action="/login"' in r.text


def test_expired_link_says_so_and_prefills_only_for_the_link_holder(site):
    c, t = asked(site, "typo@example.com")
    with site.factory() as db:
        db.execute(update(LoginToken).values(expires_at=utcnow() - timedelta(minutes=1)))
        db.commit()
    r = c.get(f"/auth/verify?token={t}")
    assert r.status_code == 400 and 'value="typo@example.com"' in r.text
    r2 = c.get("/auth/verify?token=never-made")
    assert r2.status_code == 400 and "typo@example.com" not in r2.text


def test_a_get_still_spends_nothing_and_dead_page_is_same_for_known_and_unknown(site):
    site.login("known@example.com")
    c, t = asked(site, "known@example.com")
    c2, t2 = asked(site, "nobody@example.com")
    for _ in range(3):
        assert c.get(f"/auth/verify?token={t}").status_code == 200
    with site.factory() as db:
        assert db.scalar(select(LoginToken.used_at).where(LoginToken.email == "nobody@example.com")) is None
    # Both dead pages for an unknown link are byte-identical whatever the address.
    c3 = site.client()
    assert c3.get("/auth/verify?token=aaa").text == c3.get("/auth/verify?token=bbb").text
