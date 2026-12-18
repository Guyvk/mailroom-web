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
    assert 'method="post" action="/auth/verify"' in r.text and "Log in to Mailroom</button>" in r.text
    assert "Ready to sign in" not in r.text and "Ready to log in" not in r.text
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
        assert "Ready to sign in" not in r.text and "Ready to log in" not in r.text and 'id="verify-auto"' not in r.text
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


# --- a11: the page names the address and says when the limit is hit -----------
def _norm(r, a):
    return re.sub(r'value="[0-9a-f]{64}"', "", r.text.replace(a, "ADDR"))


def test_check_your_email_shows_the_typed_address_for_everyone(site):
    site.login("known@example.com")
    c = site.client()
    r1 = site.post(c, "/login", {"email": "Known@Example.com"})
    r2 = site.post(c, "/login", {"email": "typo@exmaple.com"})
    assert "known@example.com" in r1.text and "typo@exmaple.com" in r2.text
    assert "spam folder" in r1.text and "check the address" in r1.text
    assert _norm(r1, "known@example.com") == _norm(r2, "typo@exmaple.com")


def test_typed_address_is_escaped_on_the_page(site):
    c = site.client()
    r = site.post(c, "/login", {"email": "a<b>@example.com"})
    assert r.status_code == 400 and "<b>" not in r.text                   # refused before the page


def test_limit_message_is_the_same_for_known_and_unknown_addresses(site):
    site.login("known@example.com")
    c = site.client()
    out = {}
    for who in ("known@example.com", "nobody@example.com"):
        before = len(site.mailer.outbox)
        for _ in range(site.settings.magic_link_per_window + 2):
            r = site.post(c, "/login", {"email": who})
        out[who] = r
        assert "You asked several times. Wait 15 minutes." in r.text
        assert "is on its way" not in r.text
        assert len(site.mailer.outbox) - before <= site.settings.magic_link_per_window
    a, b = out["known@example.com"], out["nobody@example.com"]
    assert a.status_code == b.status_code
    assert _norm(a, "known@example.com") == _norm(b, "nobody@example.com")


def test_address_is_not_in_the_log(site, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    site.post(site.client(), "/login", {"email": "secret.person@example.com"})
    assert "secret.person" not in caplog.text


# --- a9: one box, one main button, "Use my password" opens the password box ----
def test_login_page_has_one_box_and_one_main_button(site):
    c = site.client()
    r = c.get("/login")
    assert r.status_code == 200
    assert "Email me a log-in link</button>" in r.text and "Use my password" in r.text
    assert 'type="password"' not in r.text and "only if you set one" not in r.text
    assert r.text.count('type="submit"') == 1 or r.text.count("<button") == 1


def test_use_my_password_opens_the_password_box_and_back(site):
    c = site.client()
    r = c.get("/login?password=1&next=%2Fcontacts")
    assert 'type="password"' in r.text and ">Log in</button>" in r.text
    assert "Email me a log-in link instead" in r.text and "next=/contacts" in r.text
    assert "Email me a log-in link</button>" not in r.text


def test_password_login_and_link_still_work_and_wrong_answers_are_the_same(site):
    from mailroom_web import auth
    site.login("pw@example.com")
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == "pw@example.com"))
        db.execute(update(User).where(User.id == u.id).values(password_hash=__import__("mailroom_web.security", fromlist=["x"]).hash_password("correct horse battery")))
        db.commit()
    c = site.client()
    assert site.post(c, "/login", {"email": "pw@example.com", "password": "correct horse battery"}).status_code == 303
    outs = []
    for email, pw in (("pw@example.com", "wrong password here"), ("nobody@example.com", "wrong password here"),
                      ("known@example.com", "wrong password here")):
        r = site.post(site.client(), "/login", {"email": email, "password": pw})
        assert r.status_code == 400 and 'type="password"' in r.text      # stays in password mode
        outs.append(re.sub(r'value="[^"]*"', "", r.text))
    assert outs[0] == outs[1] == outs[2]                                  # unknown, wrong and no password: one answer
    n = len(site.mailer.outbox)
    r = site.post(site.client(), "/login", {"email": "pw@example.com", "link": "1"})
    assert r.status_code == 200 and len(site.mailer.outbox) == n + 1
