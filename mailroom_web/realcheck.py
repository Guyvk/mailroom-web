"""Real-mailbox check (slice 23): run the normal sync read against a real server
without being able to change anything, and print counts and timings only.

The real run happens in a separate routine that holds the credentials, never in
the builder. Guarantees (tests/test_realcheck.py, with the fake server):

- Every IMAP command goes through `GuardedConn`, a whitelist: LOGIN, CAPABILITY,
  LIST, EXAMINE (select readonly), SEARCH, FETCH with BODY.PEEK / FLAGS / headers
  only, LOGOUT. Anything else (STORE, COPY, MOVE, APPEND, EXPUNGE, a plain SELECT,
  DELETE, CREATE, RENAME ...) is recorded as a violation, never sent, and fails the run.
- SMTP is connect + login + quit (`GuardedSmtp`); sending is a violation.
- The sync runs into an in-memory SQLite database: nothing is written to disk.
- Login and STARTTLS are done by `imap_client.connect_imap` (the app's own read-only
  connector) before the guard wraps the connection; every command after that is guarded.
- Output is numbers and fixed labels. No subject, name, address, text, host or
  user name ever appears in the output or the log.
"""

import json
import os
import re
import secrets
import smtplib
import ssl
import time
from collections import Counter
from datetime import timedelta

ALLOWED_PLAIN = ("LOGIN", "CAPABILITY", "LIST", "EXAMINE", "SEARCH", "FETCH", "LOGOUT")


class Forbidden(Exception):
    """A command outside the read-only whitelist was attempted."""


class Recorder:
    def __init__(self):
        self.commands = []
        self.violations = []

    def ok(self, name):
        self.commands.append(name)

    def bad(self, name):
        self.violations.append(name)
        raise Forbidden(name)


# A FETCH may ask only for these items (BODY.PEEK of any part is fine: it never sets \\Seen).
_FETCH_ITEM = re.compile(r"UID|FLAGS|INTERNALDATE|RFC822\.SIZE|ENVELOPE|"
                         r"BODY\.PEEK\[[^\]]*\](?:<[0-9.]+>)?", re.I)


def fetch_allowed(spec: str) -> bool:
    if re.search(r"[\r\n\x00]", spec) or spec.count("(") != spec.count(")"):
        return False
    if not _FETCH_ITEM.search(spec):
        return False
    rest = _FETCH_ITEM.sub("", spec).replace("(", "").replace(")", "").strip()
    return rest == ""


_SAFE_WORD = re.compile(r"^[A-Za-z0-9 :,.*\-]*$")
_SET = re.compile(r"^[0-9,:*]+$")


def _no_breaks(*args):
    """No argument may carry a line break or NUL: that would put a second command on the wire."""
    for a in args:
        if isinstance(a, (bytes, bytearray)):
            a = a.decode("latin-1")
        if isinstance(a, str) and re.search(r"[\r\n\x00]", a):
            return False
    return True


class GuardedConn:
    """Wraps an IMAP connection. Only whitelisted commands reach it."""

    def __init__(self, conn, rec: Recorder):
        self._c, self._r = conn, rec

    def login(self, user, password):
        self._r.ok("LOGIN")
        return self._c.login(user, password)

    def authenticate(self, *a, **k):
        self._r.ok("LOGIN")
        return self._c.authenticate(*a, **k)

    def capability(self):
        self._r.ok("CAPABILITY")
        return self._c.capability()

    def list(self, *a):
        if a or not _no_breaks(*a):
            self._r.bad("LIST-ARGS")
        self._r.ok("LIST")
        return self._c.list(*a)

    def select(self, mailbox, readonly=False):
        if not readonly:
            self._r.bad("SELECT")
        name = str(mailbox)
        if not _no_breaks(name) or '"' in name.strip().strip('"') or "\\" in name:
            self._r.bad("SELECT-NAME")
        self._r.ok("EXAMINE")
        return self._c.select(mailbox, readonly=True)

    def response(self, code):               # reads a stored answer; sends nothing
        return self._c.response(code)

    def uid(self, command, *args):
        cmd = (command or "").upper()
        if not _no_breaks(command, *args):
            self._r.bad("LINE-BREAK")
        if cmd == "SEARCH":
            words = [str(a) for a in args if a is not None]
            if not all(_SAFE_WORD.match(w) for w in words):
                self._r.bad("SEARCH-UNSAFE")
            self._r.ok("SEARCH")
        elif cmd == "FETCH":
            if not args or not _SET.match(str(args[0])):
                self._r.bad("FETCH-SET")
            spec = " ".join(str(a) for a in args[1:] if a is not None)
            if not fetch_allowed(spec):
                self._r.bad("FETCH-UNSAFE")
            self._r.ok("FETCH")
        else:
            self._r.bad(cmd or "UID")
        return self._c.uid(command, *args)

    def logout(self):
        self._r.ok("LOGOUT")
        return self._c.logout()

    def __getattr__(self, name):             # store, copy, append, expunge, delete, ...
        self._r.bad(name.upper())


class GuardedSmtp:
    """Connect + login + quit. Anything that sends is a violation."""

    def __init__(self, smtp, rec: Recorder):
        self._s, self._r = smtp, rec

    def starttls(self, *a, **k):
        return self._s.starttls(*a, **k)

    def login(self, user, password):
        self._r.ok("SMTP-LOGIN")
        return self._s.login(user, password)

    def quit(self):
        return self._s.quit()

    def __getattr__(self, name):
        self._r.bad("SMTP-" + name.upper())


def smtp_check(host, port, user, password, rec, factory=None):
    """Log in to the SMTP server and quit. Returns None or a fixed error label."""
    try:
        if factory is None:
            from .imap_client import ImapError, check_host
            try:
                check_host(host, False)             # invariant 10: never a private address
            except ImapError:
                return "smtp host refused"
        if factory is not None:
            s = factory(host, port)
        elif port == 465:
            s = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60)
        else:
            s = smtplib.SMTP(host, port, timeout=60)
        g = GuardedSmtp(s, rec)
        if factory is None and port != 465:
            g.starttls(context=ssl.create_default_context())
        g.login(user, password)
        g.quit()
        return None
    except Forbidden:
        raise
    except smtplib.SMTPAuthenticationError:
        return "smtp login rejected"
    except Exception as e:
        return f"smtp problem ({type(e).__name__})"


_NAME = re.compile(r"^REAL_([A-Z0-9]+)_IMAP_HOST$")


def mailboxes_from_env(env=None):
    """[{name, imap_host, imap_port, user, password, smtp_host, smtp_port}] from REAL_<NAME>_*."""
    env = os.environ if env is None else env
    out = []
    for key in sorted(env):
        m = _NAME.match(key)
        if not m:
            continue
        n = m.group(1)
        g = lambda s, d="": env.get(f"REAL_{n}_{s}", d)          # noqa: E731
        try:
            ports = int(g("IMAP_PORT", "993") or 993), int(g("SMTP_PORT", "587") or 587)
        except ValueError:
            raise ValueError(f"a port variable of mailbox number {len(out) + 1} is not a number")
        out.append(dict(name=n, imap_host=g("IMAP_HOST"), imap_port=ports[0],
                        user=g("USER"), password=g("PASSWORD"), smtp_host=g("SMTP_HOST"),
                        smtp_port=ports[1]))
    return out


def run(boxes, connect_factory=None, smtp_factory=None, now=None, max_passes=14):
    """Run the check. `connect_factory(params)` returns a raw IMAP connection (default:
    a real one). Returns (report dict, ok bool). The report holds numbers only."""
    from . import admin, conversations, sync, today
    from .config import Settings
    from .db import init_db, make_engine, make_session_factory
    from .models import Message, User, utcnow
    from .security import SecretBox
    from .tenant import TenantScope
    from sqlalchemy import select

    now = now or utcnow()
    rec = Recorder()
    report = {"mailboxes": [], "violations": 0}
    try:
        key = secrets.token_urlsafe(24)
        # In memory: nothing is ever written to disk, so a killed run leaves nothing behind.
        # A throwaway KEK derived from the throwaway key: the in-memory database dies with the run.
        settings = Settings(secret_key=key, database_url="sqlite://", kek_file="", allow_dev_kek=True,
                            allow_private_hosts=False, mailbox_limit=max(5, len(boxes)))
        engine = make_engine(settings.database_url)
        from . import crypto
        kek = crypto.load_kek(settings)
        init_db(engine, kek=kek)
        factory = make_session_factory(engine, kek)
        box = SecretBox(key)
        real = connect_factory or sync.real_connect(settings)

        def guarded(params):
            return GuardedConn(real(params), rec)

        with factory() as db:
            user = User(email="check@realcheck.invalid")
            db.add(user)
            db.commit()
            scope = TenantScope(db, user, settings, box)
            user_id = user.id
            ids = []
            for b in boxes:
                mb = scope.create_mailbox(label=f"box{len(ids) + 1}", imap_host=b["imap_host"],
                                          imap_port=b["imap_port"], username=b["user"],
                                          password=b["password"], smtp_host=b["smtp_host"],
                                          smtp_port=b["smtp_port"])
                ids.append(mb.id)
        for i, (b, mid) in enumerate(zip(boxes, ids), 1):
            row = {"mailbox": i, "passes": 0, "seconds": 0.0, "errors": {}}
            started = time.monotonic()
            for _ in range(max_passes):
                row["passes"] += 1
                ok = sync.sync_mailbox(factory, mid, settings, box, guarded, now=now)
                with factory() as db:
                    from .models import Mailbox
                    mb = db.get(Mailbox, mid)
                    if not ok:
                        row["errors"] = {admin.error_class(mb.last_error): 1}
                        break
                    if mb.months_read >= settings.history_months:
                        break
            else:
                row["errors"] = {"history not fully read": 1}
            row["seconds"] = round(time.monotonic() - started, 2)
            if b["smtp_host"]:
                label = smtp_check(b["smtp_host"], b["smtp_port"], b["user"], b["password"], rec,
                                   smtp_factory)
                row["smtp"] = "ok" if label is None else label
            with factory() as db:
                crypto.unlock(db, user_id)
                msgs = list(db.scalars(select(Message).where(Message.mailbox_id == mid)))
                row["messages_read"] = len(msgs)
                row["inbox"] = sum(1 for m in msgs if m.direction == "inbox")
                row["sent"] = sum(1 for m in msgs if m.direction == "sent")
                keys = conversations.thread_keys(msgs)
                row["conversations"] = len(set(keys.values()))
            report["mailboxes"].append(row)
        with factory() as db:
            user = db.scalar(select(User))
            data = today.build_today(TenantScope(db, user, settings, box), now)
            report["waiting_on_you"] = len(data["waiting"])
            report["piles"] = dict(data["counts"])
        engine.dispose()
    except Forbidden:
        pass
    finally:
        pass
    report["violations"] = len(rec.violations)
    report["violation_kinds"] = dict(Counter(rec.violations))
    report["commands"] = dict(Counter(rec.commands))
    ok = not rec.violations and all(not r["errors"] and r.get("smtp", "ok") == "ok"
                                    for r in report["mailboxes"]) and bool(report["mailboxes"])
    report["result"] = "ok" if ok else "failed"
    return report, ok


def main(argv=None, env=None):
    try:
        boxes = mailboxes_from_env(env)
    except ValueError as e:
        print(json.dumps({"result": "failed", "error": str(e)}))
        return 2
    if not boxes:
        print(json.dumps({"result": "failed", "error": "no REAL_<NAME>_IMAP_HOST variables set"}))
        return 2
    report, ok = run(boxes)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if ok else 1
