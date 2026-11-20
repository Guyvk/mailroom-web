"""The lab's server: the real app on a local port with fake IMAP servers (one per mailbox), a memory mailer and
a fake send transport. Nothing touches the network. One fresh site per persona."""
import pathlib
import re
import socket
import threading
import time
from email.header import Header
from email.utils import formataddr
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import worker
from mailroom_web.app import create_app
from mailroom_web.mailer import MemoryMailer
from mailroom_web.models import User, utcnow
from mailroom_web.security import SecretBox
from mailroom_web.tenant import TenantScope

from ..conftest import SECRET, make_settings
from ..fakeimap import FakeServer, make_raw
from ..fakesend import FakeTransport
from .data import NOW, build_mail


def _enc_addr(value):
    """'Name <a@b>' with a non-ASCII name -> an RFC 2047 encoded header, as real mail has it."""
    m = re.match(r"^(.*?)\s*<([^>]+)>$", value)
    return formataddr((str(Header(m.group(1), "utf-8")) if m and not m.group(1).isascii() else (m.group(1) if m else ""), m.group(2))) \
        if m else value


class Router:
    """connect(params) -> the fake server of the mailbox whose username is params['username']."""

    def __init__(self):
        self.servers = {}

    def connect(self, params=None):
        user = params["username"] if isinstance(params, dict) else getattr(params, "username")
        return self.servers[user].connect(params)


class Lab:
    def __init__(self, tmp: pathlib.Path, persona):
        self.persona = persona
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        self.email = persona["mailboxes"][0][1]
        # The same views as production: the Mac-style Digest, Contacts and Pipeline are switched on.
        self.settings = make_settings(database_url=f"sqlite:///{tmp / 'lab.db'}", base_url=self.url,
                                      carbon_views=("today", "crm", "pipeline"))
        self.mailer = MemoryMailer()
        self.router = Router()
        self.app = create_app(self.settings, mailer=self.mailer,
                              connection_tester=lambda params: (True, "Incoming mail works."),
                              imap_connect=self.router.connect)
        self.factory = self.app.state.session_factory
        self.box = SecretBox(SECRET)
        self.transport = FakeTransport()
        self.server = __import__("uvicorn").Server(__import__("uvicorn").Config(self.app, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)
        assert self.server.started
        self.mail = build_mail(persona)

    def seed(self):
        """Create the user and the mailboxes, fill the fake servers with the persona's mail, sync once."""
        shift = utcnow() - NOW
        with self.factory() as db:
            user = User(email=self.email)
            db.add(user)
            db.commit()
            scope = TenantScope(db, user, self.settings, self.box)
            for label, addr in self.persona["mailboxes"]:
                self.router.servers[addr] = FakeServer()
                scope.create_mailbox(label=label, imap_host="imap.example.com", imap_port=993, username=addr,
                                     password="app-pass-for-lab", smtp_host="smtp.example.com", smtp_port=587)
        for m in self.mail["messages"]:
            addr = self.persona["mailboxes"][m["box"]][1]
            date = m["date"] + shift
            raw = make_raw(_enc_addr(m["sender"]), _enc_addr(m["to"]), Header(m["subject"], "utf-8").encode(), m["body"], date, message_id=m["message_id"],
                           in_reply_to=m.get("in_reply_to"), extra=m.get("extra"))
            self.router.servers[addr].add(m["folder"], m["uid"], raw, date)
        self.work()
        self.work()
        with self.factory() as db:
            user = db.scalar(select(User).where(User.email == self.email))
            TenantScope(db, user, self.settings, self.box).sync_contacts()
            db.commit()

    def work(self, later=0):
        worker.sweep(self.factory, self.settings, self.box, self.router.connect, force=True,
                     now=utcnow() + timedelta(seconds=later), transport=self.transport)

    def seed_projects(self):
        """The persona's own projects (made up) on the first board; stage names that do not exist are skipped."""
        with self.factory() as db:
            user = db.scalar(select(User).where(User.email == self.email))
            scope = TenantScope(db, user, self.settings, self.box)
            for title, who, stage in self.persona["projects"]:
                try:
                    scope.create_project(dict(title=title, organisation=who, stage=stage, next_step="Reply"))
                except Exception:
                    pass

    def login_link(self):
        return re.search(r"http://\S+token=[\w-]+", self.mailer.outbox[-1]["body"]).group(0)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=5)
