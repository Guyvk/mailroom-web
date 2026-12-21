"""18 Dec 2026: an account made with a typed invite code had no data key. Its first page made the key in one
transaction and read it on a second connection in the same request, which waited for the first one for ever, and the
sync worker queued up behind it. Only a real Postgres shows the wait (skipped where there is none)."""
import time

from sqlalchemy import delete, func, select, text

from mailroom_web import db as dbmod
from mailroom_web.models import User, UserKey, UserPref

from .pgfixture import pg_cluster, pg_url  # noqa: F401  (fixtures)
from .test_confirm_invite import claim, ticket_of
from .test_invite_only import ask_link, invite_site, new_code, spend


def keys(site):
    with site.factory() as db:
        return db.scalar(select(func.count()).select_from(UserKey))


def signed_up_with_a_code(site):
    c = site.client()
    r = spend(site, c, ask_link(site, c, "new@example.com"))
    r = claim(site, c, ticket_of(r), new_code(site))
    assert r.status_code == 303 and r.headers["location"] == "/mailboxes/new"
    return c


def quick(c, path):
    began = time.monotonic()
    assert c.get(path).status_code == 200
    assert time.monotonic() - began < dbmod.LOCK_TIMEOUT_MS / 1000 / 2       # no wait for a lock


def test_an_account_made_with_a_code_has_its_key_at_once():
    site = invite_site()
    signed_up_with_a_code(site)
    assert keys(site) == 1


def test_the_first_page_after_a_code_does_not_wait_for_itself(pg_url):
    site = invite_site(database_url=pg_url)
    c = signed_up_with_a_code(site)
    assert keys(site) == 1
    quick(c, "/mailboxes/new")


def test_the_first_page_after_the_one_click_invite_does_not_wait_for_itself(pg_url):
    from .test_invite_link import invited
    site = invite_site(database_url=pg_url, waitlist_auto_invite=True)
    t = invited(site)
    c = site.client()
    r = site.post(c, "/auth/welcome", {"token": t})
    assert r.status_code == 303 and r.headers["location"] == "/mailboxes/new"
    assert keys(site) == 1
    quick(c, "/mailboxes/new")


def test_the_first_page_after_google_and_a_code_does_not_wait_for_itself(pg_url):
    from .test_googlelogin import mk, start
    site, _ = mk(signup_mode="invite", database_url=pg_url)
    c = site.client()
    _, state, _ = start(site, c)
    r = c.get(f"/login/google/callback?code=x&state={state}")
    assert r.status_code == 200 and keys(site) == 0
    assert claim(site, c, ticket_of(r), new_code(site)).status_code == 303
    assert keys(site) == 1
    quick(c, "/mailboxes/new")


def test_an_account_without_a_key_gets_one_before_the_page_is_drawn(pg_url):
    site = invite_site(database_url=pg_url)
    c = signed_up_with_a_code(site)
    with site.factory() as db:
        db.execute(delete(UserKey))
        db.commit()
    quick(c, "/start")
    assert keys(site) == 1
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_waiting_for_a_lock_has_an_end(pg_url):
    engine = dbmod.make_engine(pg_url)
    with engine.connect() as conn:
        assert conn.execute(text("SHOW lock_timeout")).scalar() == "15s"
    engine.dispose()


def test_a_refused_settings_save_does_not_wait_for_itself(pg_url):
    """b2: the refusal page opens a second connection after the request; an account without a key must not block on it."""
    site = invite_site(database_url=pg_url)
    c = signed_up_with_a_code(site)
    with site.factory() as db:
        db.execute(delete(UserPref))        # sealed with the old key: an account without a key has no sealed rows
        db.execute(delete(UserKey))
        db.commit()
    began = time.monotonic()
    r = site.post(c, "/settings/boards", {"name": ""})
    assert r.status_code in (400, 409) and 'id="settingsRefused"' in r.text
    assert time.monotonic() - began < dbmod.LOCK_TIMEOUT_MS / 1000 / 2
    assert keys(site) == 1
