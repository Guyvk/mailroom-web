"""The optional account password (invariant 7)."""
import logging
from datetime import timedelta

from sqlalchemy import select, update

from mailroom_web import auth
from mailroom_web.models import Session as SessionRow, User, utcnow
from mailroom_web.security import hash_password, password_ok

PW = "correct horse battery"
WHO = "ann@example.com"


def save(site, c, new=PW, again=None, **kw):
    return site.post(c, "/settings/password", {"new": new, "again": new if again is None else again, **kw})


def stored(site, email=WHO):
    with site.factory() as db:
        return db.scalar(select(User.password_hash).where(User.email == email))


def make_old(site):
    with site.factory() as db:
        db.execute(update(SessionRow).values(created_at=utcnow() - timedelta(hours=2)))
        db.commit()


def test_hash_is_salted_and_one_way():
    a, b = hash_password(PW), hash_password(PW)
    assert a != b and PW not in a and len(a) <= 200
    assert password_ok(PW, a) and not password_ok(PW + "x", a)
    assert not password_ok("", None) and not password_ok(PW, None) and not password_ok(PW, "junk")


def test_set_then_log_in_with_it(site):
    c = site.login(WHO)
    assert "Set password" in c.get("/settings").text
    r = save(site, c)
    assert r.status_code == 303 and "password=set" in r.headers["location"]
    assert stored(site).startswith("scrypt$") and PW not in stored(site)
    note = site.mailer.outbox[-1]
    assert note["to"] == WHO and "password was set" in note["subject"] and PW not in note["body"]
    sent = len(site.mailer.outbox)
    c2 = site.client()
    r = site.post(c2, "/login", {"email": "Ann@Example.com", "password": PW})
    assert r.status_code == 303 and len(site.mailer.outbox) == sent
    page = c2.get("/settings").text
    assert "Change password" in page and stored(site) not in page


def test_wrong_unknown_and_unset_get_the_same_answer(site):
    c = site.login(WHO)
    save(site, c)
    site.login("bob@example.com")
    sent = len(site.mailer.outbox)
    seen = set()
    for email in (WHO, "nobody@example.com", "bob@example.com"):
        c2 = site.client()
        r = site.post(c2, "/login", {"email": email, "password": "not the password"})
        assert r.status_code == 400 and "mr_session" not in c2.cookies
        seen.add(r.text.split('class="error">')[1].split("</p>")[0])
    assert len(seen) == 1 and len(site.mailer.outbox) == sent
    with site.factory() as db:
        assert db.scalar(select(User).where(User.email == "nobody@example.com")) is None


def test_email_link_button_wins_over_a_filled_in_password(site):
    r = site.post(site.client(), "/login", {"email": WHO, "password": "whatever else", "link": "1"})
    assert r.status_code == 200 and "Check your email" in r.text and len(site.mailer.outbox) == 1


def test_tries_are_limited_per_address_but_the_link_still_works(site):
    c = site.login(WHO)
    save(site, c)
    c2 = site.client()
    codes = [site.post(c2, "/login", {"email": WHO, "password": "wrong wrong wrong"}).status_code for _ in range(11)]
    assert codes == [400] * 10 + [429]
    assert site.post(c2, "/login", {"email": WHO, "password": PW}).status_code == 429
    assert site.post(c2, "/login", {"email": WHO}).status_code == 200


def test_bad_new_passwords_are_refused(site):
    c = site.login(WHO)
    for kw, code in (({"new": "short"}, "short"), ({"new": "x" * 201}, "long"), ({"new": WHO}, "email"),
                     ({"new": PW, "again": PW + "x"}, "match")):
        r = save(site, c, **kw)
        assert r.headers["location"] == "/settings?page=account&password=" + code
        assert auth.PASSWORD_ERRORS[code].split("'")[0] in c.get(r.headers["location"]).text
    assert stored(site) is None


def test_change_needs_the_current_password_or_a_fresh_sign_in(site):
    c = site.login(WHO)
    save(site, c)
    make_old(site)
    before = stored(site)
    assert save(site, c, new="another good one").headers["location"].endswith("password=current")
    assert site.post(c, "/settings/password", {"remove": "yes"}).headers["location"].endswith("password=current")
    assert stored(site) == before
    assert "password=set" in save(site, c, new="another good one", current=PW).headers["location"]
    assert stored(site) != before
    c2 = site.login(WHO)                                  # forgot it: an email link is a fresh sign-in
    assert "password=set" in save(site, c2, new="a third good one").headers["location"]


def test_change_logs_out_other_devices_and_remove_works(site):
    other, c = site.login(WHO), site.login(WHO)
    stranger = site.login("bob@example.com")
    save(site, c)
    assert other.get("/settings").status_code == 303
    assert c.get("/settings").status_code == 200 and stranger.get("/settings").status_code == 200
    r = site.post(c, "/settings/password", {"remove": "yes"})
    assert "password=removed" in r.headers["location"] and stored(site) is None
    assert site.post(site.client(), "/login", {"email": WHO, "password": PW}).status_code == 400


def test_password_is_never_logged_and_needs_a_sign_in(site, caplog):
    caplog.set_level(logging.DEBUG)
    c = site.login(WHO)
    save(site, c)
    site.post(site.client(), "/login", {"email": WHO, "password": PW})
    assert PW not in caplog.text and stored(site) not in caplog.text
    r = site.post(site.client(), "/settings/password", {"new": PW, "again": PW})
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_a_failed_notice_does_not_undo_the_change(site):
    c = site.login(WHO)

    def broken(*a, **kw):
        raise ConnectionRefusedError("down")
    site.mailer.send = broken
    assert "password=set" in save(site, c).headers["location"]
    assert stored(site)


def test_google_contacts_has_its_own_switch_on_a_server():
    """Setting the Google client for log-in must not show the (unverified) Contacts import."""
    from mailroom_web.config import load_settings
    env = {"MAILROOM_SECRET_KEY": "test-secret-key-0123456789abcdef", "DATABASE_URL": "sqlite://", "ALLOW_DEV_KEK": "1",
           "GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "made-up", "GOOGLE_LOGIN": "1"}
    s = load_settings(env)
    assert s.google_configured and s.google_login and not s.google_contacts
    assert load_settings({**env, "GOOGLE_CONTACTS": "1"}).google_contacts


# --- a10: one box with Show, stays on the card, says it worked, Logging in first ---
def test_settings_has_logging_in_first_with_one_password_box_and_show(site):
    c = site.login(WHO)
    r = c.get("/settings")
    assert r.status_code == 200
    assert r.text.index('id="spp-account"') < r.text.index('id="spp-mailboxes"')          # at the top
    form = r.text.split('action="/settings/password"')[1].split("</form>")[0]
    assert 'id="pw-new"' in form and 'name="again"' not in form and "same password again" not in form
    assert 'data-show="pw-new"' in form and "minlength=\"10\"" in form
    assert "<script>" not in r.text and "data-show" in c.get("/static/m/settings.js").text


def test_saving_one_box_stays_on_the_card_and_says_it_worked(site):
    c = site.login(WHO)
    r = site.post(c, "/settings/password", {"new": PW})            # no second box
    assert r.status_code == 303 and r.headers["location"] == "/settings?page=account&password=set"
    assert stored(site)
    page = c.get("/settings?page=account&password=set")
    assert 'id="spp-account"' in page.text and 'data-page="account" aria-labelledby="spt-account">' in page.text
    assert "Password set. You can use it the next time you log in." in page.text
    assert "Saved." not in page.text.split('id="pw-done"')[0].split('class="sub"')[-1]   # no generic Saved at the top
    assert PW not in page.text
    assert "Password removed" in c.get("/settings?password=removed").text
    assert "Password set." not in c.get("/settings").text          # the message is not sticky


def test_ten_character_minimum_and_old_two_box_form_still_checked(site):
    c = site.login(WHO)
    assert site.post(c, "/settings/password", {"new": "short"}).headers["location"].endswith("password=short")
    assert stored(site) is None
    assert site.post(c, "/settings/password", {"new": PW, "again": PW + "x"}).headers["location"].endswith("password=match")
    assert site.post(c, "/settings/password", {"new": WHO}).headers["location"].endswith("password=email")
