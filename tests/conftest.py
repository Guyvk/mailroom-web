import os
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from mailroom_web.app import create_app
from mailroom_web.config import Settings
from mailroom_web.mailer import MemoryMailer
from mailroom_web.security import SecretBox, csrf_token_for
from mailroom_web.worker import sweep  # noqa: F401

from .fakeimap import FakeServer

from mailroom_web import crypto
crypto.TEST_READER = True          # test code (never app code) may read sealed rows without unlocking first

SECRET = "test-secret-key-0123456789abcdef"
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


def make_settings(**kw):
    base = dict(secret_key=SECRET, database_url="sqlite://",
                base_url="http://testserver", allow_private_hosts=True,
                signup_mode="open", kek_file="", allow_dev_kek=True,
                domain_lookup=False)         # a5: tests never reach the network; a test that wants it passes a fake transport
    base.update(kw)
    if (not base["database_url"].startswith("sqlite") or base["base_url"].startswith("https://")) and "kek_file" not in kw:
        # ALLOW_DEV_KEK is refused for Postgres and https (slice 67): a throwaway key file, the same for the whole run
        base.update(kek_file=_pg_kek(), allow_dev_kek=False)
    return Settings(**base)


_PG_KEK = []


def _pg_kek():
    if not _PG_KEK:
        import tempfile
        d = tempfile.mkdtemp(prefix="mrkek")
        path = os.path.join(d, "kek")
        with open(path, "w") as f:
            f.write(crypto.new_kek_text())
        os.chmod(path, 0o600)
        _PG_KEK.append(path)
    return _PG_KEK[0]


class ScanningClient(TestClient):
    """b13: contacts are scanned from stored mail by the worker after a sync, not on a look at the CRM. Tests that put
    mail rows in the database directly and then look stand in for "the worker has run since": every GET first runs the
    worker's own contact scan for every user. `Site.client(scan=False)` is the plain client (a look scans nothing)."""
    site = None

    def request(self, method, url, *args, **kwargs):
        if self.site is not None and method.upper() == "GET" and not str(url).startswith("/static"):
            self.site.worker_scan()
        return super().request(method, url, *args, **kwargs)


class Site:
    """An app plus helpers for acting as several users."""

    def __init__(self, ms=None, ai=None, own_ai_http=None, google_http=None, lookup_http=None, gmail=None,
                 **settings_kw):
        self.settings = make_settings(**settings_kw)
        self.mailer = MemoryMailer()
        self.tested = []
        self.test_result = (True, "Incoming mail works.")

        def tester(params):
            self.tested.append(params)
            return self.test_result

        self.imap = None            # a FakeServer for live message reads

        def imap_connect(params):
            return self.imap.connect(params)

        self.app = create_app(self.settings, mailer=self.mailer, connection_tester=tester,
                              imap_connect=imap_connect, ms_client=ms, ai_client=ai, own_ai_http=own_ai_http, google_login_http=google_http, lookup_http=lookup_http,
                              google_mail_client=gmail)
        self.factory = self.app.state.session_factory
        self.box = SecretBox(SECRET)

    def client(self, scan=True):
        if not scan:
            return TestClient(self.app, base_url=self.settings.base_url, follow_redirects=False)
        c = ScanningClient(self.app, base_url=self.settings.base_url, follow_redirects=False)
        c.site = self
        return c

    def plain(self, client):
        """The same signed-in browser without the stand-in for the worker's contact scan (a look scans nothing)."""
        c = self.client(scan=False)
        c.cookies.update(client.cookies)
        return c

    def worker_scan(self):
        """What the worker does after a sync (worker.scan_contacts), for every user that has a mailbox."""
        from sqlalchemy import select as _select
        from mailroom_web import worker as _worker
        from mailroom_web.models import Mailbox as _Mailbox
        with self.factory() as db:
            ids = set(db.scalars(_select(_Mailbox.user_id)))
        _worker.scan_contacts(self.factory, self.settings, self.box, ids)

    def csrf(self, client):
        if not client.cookies.get("mr_csrf"):
            client.get("/login")
        return csrf_token_for(SECRET, client.cookies.get("mr_csrf"))

    def post(self, client, url, data=None, **kw):
        data = dict(data or {})
        data["csrf_token"] = self.csrf(client)
        return client.post(url, data=data, **kw)

    def login(self, email):
        c = self.client()
        r = self.post(c, "/login", {"email": email})
        assert r.status_code == 200
        body = self.mailer.outbox[-1]["body"]
        token = re.search(r"token=([\w-]+)", body).group(1)
        page = c.get(f"/auth/verify?token={token}")
        assert page.status_code == 200
        r = self.post(c, "/auth/verify", {"token": token})
        assert r.status_code == 303, r.text
        return c

    def add_mailbox(self, client, **over):
        data = dict(label="Work", imap_host="imap.example.com", imap_port="993",
                    username="me@example.com", password="s3cret-pass",
                    smtp_host="smtp.example.com", smtp_port="587")
        data.update(over)
        return self.post(client, "/mailboxes", data)


@pytest.fixture
def site(request):
    # MAILROOM_TEST_PG=1 runs every test that uses this fixture on a real (throwaway) Postgres.
    if os.environ.get("MAILROOM_TEST_PG"):
        return Site(database_url=request.getfixturevalue("pg_url"))
    return Site()


@pytest.fixture
def server():
    return FakeServer()


def d(days_ago, hour=9):
    return (NOW - timedelta(days=days_ago)).replace(hour=hour)

from .pgfixture import pg_cluster, pg_url  # noqa: E402,F401  (fixtures, used when MAILROOM_TEST_PG=1)


@pytest.fixture(autouse=True)
def _no_real_network_for_the_domain_lookup(monkeypatch):
    """a5: the work-address lookup must never reach the network in a test. Any use of the real transport fails the test."""
    from mailroom_web import domainlookup
    seen = []
    monkeypatch.setattr(domainlookup, "fetch_https", lambda *a, **k: seen.append(a))
    yield
    assert not seen, "a test reached for the network (domain lookup): pass a fake transport"
