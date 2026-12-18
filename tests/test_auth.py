import re
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import auth
from mailroom_web.models import LoginToken, Session as SessionRow, utcnow

from .conftest import Site


def test_full_magic_link_flow(site):
    c = site.login("Ann@Example.com")
    assert site.mailer.outbox[-1]["to"] == "ann@example.com"
    r = c.get("/")
    assert r.status_code == 200
    assert "Add your first mailbox" in r.text      # empty state for a new user


def test_get_verify_does_not_spend_the_link(site):
    c = site.client()
    site.post(c, "/login", {"email": "a@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    for _ in range(3):
        assert c.get(f"/auth/verify?token={token}").status_code == 200
    r = site.post(c, "/auth/verify", {"token": token})
    assert r.status_code == 303


def test_token_is_single_use(site):
    c = site.client()
    site.post(c, "/login", {"email": "a@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    assert site.post(c, "/auth/verify", {"token": token}).status_code == 303
    c2 = site.client()
    r = site.post(c2, "/auth/verify", {"token": token})
    assert r.status_code == 400 and "already used" in r.text


def test_token_expires_after_4_hours(site):
    c = site.client()
    site.post(c, "/login", {"email": "a@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    with site.factory() as db:
        tok = db.scalar(select(LoginToken))
        assert tok.expires_at - tok.created_at == timedelta(hours=4)
        assert auth.consume_link(db, token, now=utcnow() + timedelta(hours=4, minutes=1)) is None
        assert auth.consume_link(db, token, now=utcnow() + timedelta(hours=3, minutes=59)) is not None


def test_token_stored_hashed(site):
    c = site.client()
    site.post(c, "/login", {"email": "a@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    with site.factory() as db:
        stored = db.scalar(select(LoginToken.token_hash))
    assert stored != token and token not in stored and len(stored) == 64


def test_session_token_stored_hashed_and_cookie_flags(site):
    c = site.client()
    site.post(c, "/login", {"email": "a@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    r = site.post(c, "/auth/verify", {"token": token})
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Secure" not in cookie                  # http base url
    session_value = c.cookies.get("mr_session")
    with site.factory() as db:
        assert db.scalar(select(SessionRow.token_hash)) != session_value


def test_secure_cookie_on_https_base_url():
    s = Site(base_url="https://mail.example.com")
    c = s.client()
    s.post(c, "/login", {"email": "a@example.com"})
    token = re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    r = s.post(c, "/auth/verify", {"token": token})
    assert "Secure" in r.headers["set-cookie"]
    assert "https://mail.example.com/auth/verify" in s.mailer.outbox[-1]["body"]


def test_same_answer_for_new_and_known_address_and_no_enumeration(site):
    site.login("known@example.com")
    c = site.client()
    r1 = site.post(c, "/login", {"email": "known@example.com"})
    r2 = site.post(c, "/login", {"email": "nobody@example.com"})
    assert r1.status_code == r2.status_code == 200
    # The page shows the address typed (a11); apart from that it is the same for known and unknown.
    assert "known@example.com" in r1.text and "nobody@example.com" in r2.text
    norm = lambda r, a: re.sub(r'value="[0-9a-f]{64}"', "", r.text.replace(a, "ADDR"))
    assert norm(r1, "known@example.com") == norm(r2, "nobody@example.com")


def test_invalid_email_rejected_and_nothing_sent(site):
    c = site.client()
    r = site.post(c, "/login", {"email": "not-an-email"})
    assert r.status_code == 400 and site.mailer.outbox == []


def test_link_requests_are_rate_limited(site):
    c = site.client()
    for _ in range(8):
        site.post(c, "/login", {"email": "spam@example.com"})
    assert len(site.mailer.outbox) == site.settings.magic_link_per_window


def test_logout_ends_the_session(site):
    c = site.login("a@example.com")
    old = c.cookies.get("mr_session")
    assert c.get("/").status_code == 200
    assert site.post(c, "/logout").status_code == 303
    c2 = site.client()
    c2.cookies.set("mr_session", old)
    r = c2.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_login_required_everywhere(site):
    c = site.client()
    for url in ["/", "/mailboxes", "/mailboxes/new", "/mailboxes/1/edit"]:
        r = c.get(url)
        want = "/login" if url == "/" else "/login?next=" + url.replace("/", "%2F")
        assert r.status_code == 303 and r.headers["location"] == want, url


class _BrokenMailer:
    def send(self, *a, **kw):
        raise ConnectionRefusedError("mail server unreachable")


def test_login_shows_message_when_mail_cannot_be_sent(site):
    site.mailer.send = _BrokenMailer().send
    c = site.client()
    r = site.post(c, "/login", {"email": "someone@example.com"})
    assert r.status_code == 503
    assert "could not send the sign-in email" in r.text
    assert 'value="someone@example.com"' in r.text


def test_smtp_mailer_without_host_says_so():
    import pytest
    from types import SimpleNamespace
    from mailroom_web.mailer import SmtpMailer
    s = SimpleNamespace(mail_from="Mailroom <hello@example.com>", mail_smtp_host="",
                        mail_smtp_port=587, mail_smtp_user="", mail_smtp_password="")
    with pytest.raises(RuntimeError, match="MAIL_SMTP_HOST"):
        SmtpMailer(s).send("a@example.com", "s", "b")
