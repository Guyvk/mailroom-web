"""Simple start a8: the 6-digit code in the sign-in mail. Strict: random, hashed, 5 tries, 10 minutes,
only in the browser that asked, dead with the link, limits per address and per IP, same answers for all addresses."""
import logging
import re
from datetime import timedelta

from sqlalchemy import select, update

from mailroom_web import auth
from mailroom_web.models import LoginToken, User, utcnow

from .conftest import Site


def ask(site, email="a@example.com", client=None):
    c = client or site.client()
    r = site.post(c, "/login", {"email": email})
    assert r.status_code == 200, r.text
    body = site.mailer.outbox[-1]["body"]
    code = re.search(r"\n\n(\d{6})\n\n", body).group(1)
    token = re.search(r"token=([\w-]+)", body).group(1)
    return c, code, token, r


def code_post(site, c, code, **kw):
    return site.post(c, "/auth/code", {"code": code, "email": "a@example.com", **kw})


def wrong(code):
    return f"{(int(code) + 1) % 10**6:06d}"


def users(site):
    with site.factory() as db:
        return sorted(db.scalars(select(User.email)))


def test_mail_carries_the_code_and_the_page_has_a_box(site):
    c, code, token, r = ask(site)
    assert len(code) == 6 and code.isdigit()
    assert "10 minutes" in site.mailer.outbox[-1]["body"]
    assert "Or type the code from the mail" in r.text and 'action="/auth/code"' in r.text
    assert 'autocomplete="one-time-code"' in r.text and 'inputmode="numeric"' in r.text
    assert code not in r.text and token not in r.text            # never echoed on the page
    ck = r.headers["set-cookie"]
    assert "mr_code=" in ck and "HttpOnly" in ck and "SameSite=lax" in ck and "Path=/auth" in ck


def test_code_signs_in_the_browser_that_asked_and_kills_the_link(site):
    c, code, token, _ = ask(site)
    r = code_post(site, c, code)
    assert r.status_code == 303
    assert c.get("/mailboxes", follow_redirects=True).status_code == 200                  # really signed in
    assert users(site) == ["a@example.com"]
    other = site.client()                                          # the link is dead too
    r2 = site.post(other, "/auth/verify", {"token": token})
    assert r2.status_code == 400 and "already used" in r2.text


def test_link_opened_elsewhere_leaves_the_code_alive_once(site):
    """A phone, or a mail scanner that runs scripts, used the link: the browser that asked still gets in, once."""
    c, code, token, _ = ask(site)
    assert site.post(site.client(), "/auth/verify", {"token": token}).status_code == 303
    cookie = c.cookies.get("mr_code")
    assert code_post(site, c, code).status_code == 303
    assert c.get("/mailboxes", follow_redirects=True).status_code == 200
    again = site.client()
    again.cookies.set("mr_code", cookie, path="/auth")
    assert code_post(site, again, code).status_code == 400            # spent for good
    assert users(site) == ["a@example.com"]


def test_code_after_a_link_used_elsewhere_still_has_5_tries_and_10_minutes(site):
    c, code, token, _ = ask(site)
    site.post(site.client(), "/auth/verify", {"token": token})
    for _ in range(5):
        assert code_post(site, c, wrong(code)).status_code == 400
    assert "Too many wrong codes" in code_post(site, c, code).text
    c2, code2, token2, _ = ask(site, "b@example.com")
    site.post(site.client(), "/auth/verify", {"token": token2})
    with site.factory() as db:
        db.execute(update(LoginToken).values(created_at=utcnow() - timedelta(minutes=11)))
        db.commit()
    assert code_post(site, c2, code2).status_code == 400


def test_link_opened_in_the_browser_that_asked_ends_the_code(site):
    c, code, token, _ = ask(site)
    assert site.post(c, "/auth/verify", {"token": token}).status_code == 303
    assert code_post(site, c, code).status_code == 400
    with site.factory() as db:
        assert db.scalar(select(LoginToken.code_hash)) is None


def test_a_dead_link_does_not_end_the_code(site):
    c, code, token, _ = ask(site)
    assert site.post(c, "/auth/verify", {"token": "made-up"}).status_code == 400
    assert code_post(site, c, code).status_code == 303


def test_invite_only_code_is_spent_by_the_form_it_opens():
    site = Site(signup_mode="invite")
    for link_first in (False, True):
        c, code, token, _ = ask(site, f"new{link_first}@example.com")
        if link_first:
            assert site.post(site.client(), "/auth/verify", {"token": token}).status_code == 200
        cookie = c.cookies.get("mr_code")
        r = code_post(site, c, code)
        assert r.status_code == 200 and "invite" in r.text.lower() and users(site) == []
        c2 = site.client()
        c2.cookies.set("mr_code", cookie, path="/auth")
        assert code_post(site, c2, code).status_code == 400


def test_a_link_never_switches_accounts_by_itself(site):
    c = site.login("me@example.com")
    _, _, token, _ = ask(site, "other@example.com")
    page = c.get("/auth/verify", params={"token": token})
    assert page.status_code == 200 and "verify-auto" not in page.text and "verify.js" not in page.text
    assert "me@example.com" in page.text and "other@example.com" not in page.text
    _, _, mine, _ = ask(site, "me@example.com")
    assert "verify-auto" in c.get("/auth/verify", params={"token": mine}).text
    assert "verify-auto" in site.client().get("/auth/verify", params={"token": token}).text


def test_code_cannot_be_reused(site):
    c, code, token, _ = ask(site)
    assert code_post(site, c, code).status_code == 303
    c2 = site.client()
    c2.cookies.set("mr_code", c.cookies.get("mr_code") or "x", path="/auth")
    assert code_post(site, c2, code).status_code == 400
    assert code_post(site, c, code).status_code == 400


def test_other_browser_cannot_use_the_code(site):
    c, code, token, _ = ask(site)
    thief = site.client()
    r = code_post(site, thief, code)                                 # no cookie at all
    assert r.status_code == 400 and users(site) == []
    thief2 = site.client()
    thief2.get("/login")
    thief2.cookies.set("mr_code", "guessed-cookie-value", path="/auth")
    assert code_post(site, thief2, code).status_code == 400 and users(site) == []
    assert code_post(site, c, code).status_code == 303               # the real browser still works


def test_sixth_try_is_refused_even_with_the_right_code(site):
    c, code, token, _ = ask(site)
    for _ in range(5):
        r = code_post(site, c, wrong(code))
        assert r.status_code == 400 and ("did not work" in r.text or "Too many" in r.text)
    r = code_post(site, c, code)                                     # the right code, 6th try
    assert r.status_code == 400 and "Too many wrong codes" in r.text and users(site) == []
    assert site.post(site.client(), "/auth/verify", {"token": token}).status_code == 303   # the link itself still works


def test_expired_code_is_refused_but_the_link_lives_on(site):
    c, code, token, _ = ask(site)
    with site.factory() as db:
        db.execute(update(LoginToken).values(created_at=utcnow() - timedelta(minutes=11)))
        db.commit()
    r = code_post(site, c, code)
    assert r.status_code == 400 and "expired or was already used" in r.text and users(site) == []
    assert site.post(site.client(), "/auth/verify", {"token": token}).status_code == 303


def test_malformed_input_counts_as_a_try_and_never_signs_in(site):
    c, code, token, _ = ask(site)
    for junk in ("", "12345", "1234567", "abcdef", "12 34 5x", "000000" if code != "000000" else "111111"):
        assert code_post(site, c, junk).status_code == 400
    with site.factory() as db:
        assert db.scalar(select(LoginToken.code_tries)) >= 5
    assert users(site) == []


def test_spaces_in_the_code_are_fine(site):
    c, code, token, _ = ask(site)
    assert code_post(site, c, f"{code[:3]} {code[3:]}").status_code == 303


def test_asking_again_does_not_give_unlimited_guesses_per_address(site):
    """An attacker asks again and again for a victim's address: the address-wide cap stops the guessing."""
    tries = 0
    c = site.client()
    for _ in range(site.settings.magic_link_per_window):
        ask(site, "victim@example.com", client=c)
        for _ in range(auth.CODE_TRIES):
            r = code_post(site, c, "000000" if site.mailer.outbox[-1]["body"].find("000000") < 0 else "111111",
                          email="victim@example.com")
            tries += 1
    from sqlalchemy import func
    with site.factory() as db:
        total = db.scalar(select(func.sum(LoginToken.code_tries)).where(LoginToken.email == "victim@example.com"))
    assert total <= auth.CODE_TRIES_PER_ADDRESS < tries
    assert r.status_code in (400, 429) and users(site) == []


def test_per_ip_limit_applies_across_addresses(site):
    for i in range(35):
        c, code, token, _ = ask(site, f"u{i}@example.com")
        r = code_post(site, c, wrong(code), email=f"u{i}@example.com")
    assert r.status_code == 429 and "Too many tries" in r.text


def test_answers_are_the_same_for_known_and_unknown_addresses(site):
    site.login("known@example.com")
    outs = {}
    for who in ("known@example.com", "nobody@example.com"):
        c, code, token, page = ask(site, who)
        bad = code_post(site, c, wrong(code), email=who)
        outs[who] = (bad.status_code, re.sub(r'value="[^"]*"', "", bad.text.replace(who, "ADDR")),
                     re.sub(r'value="[^"]*"', "", page.text.replace(who, "ADDR")))
        c2 = site.client()
        gone = code_post(site, c2, code, email=who)
        outs[who] += (gone.status_code, re.sub(r'value="[^"]*"', "", gone.text.replace(who, "ADDR")))
    assert outs["known@example.com"] == outs["nobody@example.com"]


def test_code_is_stored_hashed_and_never_logged(site, caplog):
    caplog.set_level(logging.DEBUG)
    c, code, token, _ = ask(site, "secret.person@example.com")
    cookie = c.cookies.get("mr_code")
    with site.factory() as db:
        row = db.execute(select(LoginToken)).scalars().first()
        assert code not in (row.code_hash or "") and len(row.code_hash) == 64
        assert cookie and row.browser_hash and row.browser_hash != cookie and row.token_hash != token
    code_post(site, c, wrong(code), email="secret.person@example.com")
    assert code_post(site, c, code, email="secret.person@example.com").status_code == 303
    assert code not in caplog.text and "secret.person" not in caplog.text and token not in caplog.text
    with site.factory() as db:
        row = db.execute(select(LoginToken)).scalars().first()
        assert row.code_hash is None                                  # spent: nothing left to match


def test_codes_are_random_digits_from_a_crypto_source(monkeypatch):
    import inspect
    src = inspect.getsource(auth.new_code)
    assert "secrets.randbelow" in src and "random." not in src
    seen = {auth.new_code() for _ in range(300)}
    assert len(seen) > 250 and all(len(x) == 6 and x.isdigit() for x in seen)


def test_code_compare_is_constant_time_style():
    import inspect
    assert "compare_digest" in inspect.getsource(auth.consume_code)


def test_post_needs_csrf(site):
    c, code, token, _ = ask(site)
    assert c.post("/auth/code", data={"code": code}).status_code == 403
    assert users(site) == []


def test_rate_limited_request_shows_no_code_box_and_sets_no_cookie(site):
    c = site.client()
    for _ in range(site.settings.magic_link_per_window):
        site.post(c, "/login", {"email": "x@example.com"})
    r = site.post(site.client(), "/login", {"email": "x@example.com"})
    assert "You asked several times" in r.text and "/auth/code" not in r.text and "mr_code" not in r.headers.get("set-cookie", "")


def test_next_is_kept_through_the_code(site):
    c = site.client()
    site.post(c, "/login", {"email": "a@example.com", "next": "/mailboxes"})
    code = re.search(r"\n\n(\d{6})\n\n", site.mailer.outbox[-1]["body"]).group(1)
    r = code_post(site, c, code, next="/mailboxes")
    assert r.status_code == 303 and r.headers["location"] == "/mailboxes"
    c2 = site.client()
    site.post(c2, "/login", {"email": "b@example.com"})
    code2 = re.search(r"\n\n(\d{6})\n\n", site.mailer.outbox[-1]["body"]).group(1)
    assert code_post(site, c2, code2, next="//evil.example", email="b@example.com").headers["location"] != "//evil.example"


def test_invite_only_new_address_gets_the_code_form_not_an_account():
    site = Site(signup_mode="invite", admin_emails=("boss@example.com",))
    c, code, token, _ = ask(site, "newbie@example.com")
    r = code_post(site, c, code, email="newbie@example.com")
    assert r.status_code == 200 and "invite" in r.text.lower() and users(site) == []
    assert site.post(site.client(), "/auth/verify", {"token": token}).status_code == 400       # the link was spent too


def test_invite_only_admin_and_known_users_sign_in_with_code():
    site = Site(signup_mode="invite", admin_emails=("boss@example.com",))
    c, code, token, _ = ask(site, "boss@example.com")
    assert code_post(site, c, code, email="boss@example.com").status_code == 303


def test_invite_mail_code_flow_unchanged_by_the_code():
    # the typed invite code on /join still travels with the link and still works by the link
    site = Site(signup_mode="invite")
    with site.factory() as db:
        from mailroom_web.models import InviteCode
        from mailroom_web.security import hash_token
        db.add(InviteCode(code_hash=hash_token("WELCOME1")))
        db.commit()
    c = site.client()
    site.post(c, "/login", {"email": "new@example.com", "invite_code": "WELCOME1", "form": "join"})
    code = re.search(r"\n\n(\d{6})\n\n", site.mailer.outbox[-1]["body"]).group(1)
    assert code_post(site, c, code, email="new@example.com").status_code == 303
    assert users(site) == ["new@example.com"]


def test_payment_welcome_mail_has_no_code():
    site = Site()
    with site.factory() as db:
        auth.request_link(db, site.settings, site.mailer, "buyer@example.com", welcome=True)
    assert not re.search(r"\n\n\d{6}\n\n", site.mailer.outbox[-1]["body"])
    with site.factory() as db:
        assert db.scalar(select(LoginToken.code_hash)) is None


def test_migration_0030_adds_the_code_columns_and_goes_back(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, inspect
    from .test_hosting import alembic_cfg
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_cfg(url), "head")
    cols = {c["name"] for c in inspect(create_engine(url)).get_columns("login_tokens")}
    assert {"code_hash", "browser_hash", "code_tries", "invite_hash"} <= cols
    command.downgrade(alembic_cfg(url), "0029")
    cols = {c["name"] for c in inspect(create_engine(url)).get_columns("login_tokens")}
    assert not ({"code_hash", "browser_hash", "code_tries"} & cols) and "invite_hash" in cols
    command.upgrade(alembic_cfg(url), "head")
