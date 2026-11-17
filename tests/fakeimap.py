"""A fake IMAP server at the imaplib connection level. No network.

Every command is recorded, so tests can assert what was (not) sent.
"""

import re
from datetime import datetime, timezone
from email.utils import format_datetime


def make_raw(sender, to, subject, body, date, message_id=None, in_reply_to=None,
             references=None, cc=None, extra=None):
    lines = [f"From: {sender}", f"To: {to}", f"Subject: {subject}",
             f"Date: {format_datetime(date)}"]
    if message_id:
        lines.append(f"Message-ID: <{message_id}>")
    if in_reply_to:
        lines.append(f"In-Reply-To: <{in_reply_to}>")
    if references:
        lines.append(f"References: {references}")
    if cc:
        lines.append(f"Cc: {cc}")
    for k, v in (extra or {}).items():
        lines.append(f"{k}: {v}")
    lines += ["MIME-Version: 1.0", "Content-Type: text/plain; charset=utf-8", "", body]
    return "\r\n".join(lines).encode()


class FakeServer:
    def __init__(self, sent_name="Sent", sent_flag=True, password="pw"):
        self.folders = {"INBOX": {"validity": 1, "msgs": {}},
                        sent_name: {"validity": 7, "msgs": {}}}
        self.sent_name, self.sent_flag, self.password = sent_name, sent_flag, password
        self.commands = []          # every command issued, in order
        self.fail_fetch = False
        self.fail_login = False
        self.fail_append = False
        self.appended = []

    def add(self, folder, uid, raw, date, seen=False):
        self.folders[folder]["msgs"][uid] = {"raw": raw, "date": date, "seen": seen}

    def connect(self, params=None):
        conn = FakeConn(self)
        conn.login("user", "pw")          # raises when fail_login, like the real connect
        return conn


class FakeConn:
    def __init__(self, server):
        self.s, self.folder = server, None

    def _rec(self, *cmd):
        self.s.commands.append(cmd)

    def login(self, user, password):
        self._rec("LOGIN")
        if self.s.fail_login:
            import imaplib
            raise imaplib.IMAP4.error("bad credentials")
        return "OK", [b"ok"]

    def logout(self):
        self._rec("LOGOUT")
        return "BYE", [b""]

    def list(self):
        self._rec("LIST")
        out = []
        for name in self.s.folders:
            flags = "\\HasNoChildren"
            if name == self.s.sent_name and self.s.sent_flag:
                flags += " \\Sent"
            out.append(f'({flags}) "/" "{name}"'.encode())
        return "OK", out

    def select(self, mailbox, readonly=False):
        name = mailbox.strip('"')
        self._rec("EXAMINE" if readonly else "SELECT", name)
        self.folder = name
        return "OK", [str(len(self.s.folders[name]["msgs"])).encode()]

    def response(self, code):
        if code == "UIDVALIDITY":
            return code, [str(self.s.folders[self.folder]["validity"]).encode()]
        return code, [None]

    def uid(self, command, *args):
        command = command.upper()
        self._rec(command, *[a for a in args if a is not None])
        msgs = self.s.folders[self.folder]["msgs"]
        if command == "SEARCH":
            crit = [a for a in args if a is not None]
            if crit[0] == "SINCE":
                since = datetime.strptime(crit[1], "%d-%b-%Y").replace(tzinfo=timezone.utc)
                found = [u for u, m in msgs.items() if m["date"] >= since]
                if "BEFORE" in crit:
                    before = datetime.strptime(crit[crit.index("BEFORE") + 1],
                                               "%d-%b-%Y").replace(tzinfo=timezone.utc)
                    found = [u for u in found if msgs[u]["date"] < before]
            elif crit[0] == "UNSEEN":
                found = [u for u, m in msgs.items() if not m["seen"]]
            elif crit[0] == "UID":
                low = int(crit[1].split(":")[0])
                found = [u for u in msgs if u >= low]
                if not found and msgs:           # real servers return the last one
                    found = [max(msgs)]
            else:
                found = list(msgs)
            return "OK", [" ".join(str(u) for u in sorted(found)).encode()]
        if command == "FETCH":
            if self.s.fail_fetch:
                return "NO", [b"fetch failed"]
            uids = [int(x) for x in args[0].split(",")]
            spec = args[1]
            out = []
            for u in uids:
                if u not in msgs:
                    continue
                if "BODY.PEEK[" not in spec and "BODY[" in spec:
                    msgs[u]["seen"] = True          # a non-PEEK fetch would do this
                out.append((f"{u} (UID {u} BODY[] {{{len(msgs[u]['raw'])}}}".encode(),
                            msgs[u]["raw"]))
                out.append(b")")
            return "OK", out
        # STORE / COPY / EXPUNGE etc.: recorded above; a real server would act.
        return "OK", [b""]

    # Anything below must never be called by the sync code.
    def store(self, *a):
        self._rec("STORE", *a); return "OK", [b""]

    def append(self, *a):
        self._rec("APPEND", *a)
        if self.s.fail_append:
            return "NO", [b"over quota"]
        self.s.appended.append(a)
        return "OK", [b""]

    def expunge(self):
        self._rec("EXPUNGE"); return "OK", [b""]

    def copy(self, *a):
        self._rec("COPY", *a); return "OK", [b""]

    def delete(self, *a):
        self._rec("DELETE", *a); return "OK", [b""]


FORBIDDEN = {"STORE", "APPEND", "EXPUNGE", "COPY", "MOVE", "DELETE", "CREATE",
             "RENAME", "SELECT"}
