"""Fake IMAP and SMTP servers on real local TCP sockets, for scripts/stack_check.sh.

Both speak just enough of the protocol for the app's real clients (imaplib, smtplib)
over STARTTLS, using a certificate made by the check script (trusted through
SSL_CERT_FILE). They record every command, so the check can prove that fetching
issued no write and that a reply produced exactly one SMTP delivery and one APPEND.
Everything here is made up; nothing leaves the machine.
"""

import base64
import socket
import ssl
import threading
from email.utils import format_datetime


def make_raw(sender, to, subject, body, date, message_id):
    return "\r\n".join([f"From: {sender}", f"To: {to}", f"Subject: {subject}",
                        f"Date: {format_datetime(date)}", f"Message-ID: <{message_id}>",
                        "MIME-Version: 1.0", "Content-Type: text/plain; charset=utf-8", "",
                        body]).encode()


class _Server:
    def __init__(self, certfile, keyfile):
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(certfile, keyfile)
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.lock = threading.Lock()
        self.commands = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._safe, args=(conn,), daemon=True).start()

    def _safe(self, conn):
        try:
            self.handle(conn)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def record(self, *cmd):
        with self.lock:
            self.commands.append(cmd)

    def close(self):
        self.sock.close()


def _readline(f):
    line = f.readline()
    if not line:
        raise EOFError
    return line.rstrip(b"\r\n").decode("utf-8", "replace")


class FakeImap(_Server):
    def __init__(self, certfile, keyfile, user, password, inbox, sent=()):
        super().__init__(certfile, keyfile)
        self.user, self.password = user, password
        self.folders = {"INBOX": dict(inbox), "Sent": dict(sent)}     # name -> {uid: (raw, unseen)}
        self.appended = []

    def handle(self, conn):
        reader = conn.makefile("rb")
        send = lambda text: conn.sendall(text.encode() if isinstance(text, str) else text)   # noqa: E731
        send("* OK IMAP4rev1 ready\r\n")
        folder = None
        while True:
            line = _readline(reader)
            tag, _, rest = line.partition(" ")
            cmd, _, args = rest.partition(" ")
            cmd = cmd.upper()
            if cmd == "UID":
                sub, _, args = args.partition(" ")
                self.record("UID " + sub.upper())
                cmd = "UID " + sub.upper()
            else:
                readonly_select = cmd == "EXAMINE"
                self.record(cmd)
            if cmd == "CAPABILITY":
                send("* CAPABILITY IMAP4rev1 STARTTLS\r\n" + f"{tag} OK done\r\n")
            elif cmd == "STARTTLS":
                send(f"{tag} OK Begin TLS\r\n")
                conn = self.ctx.wrap_socket(conn, server_side=True)
                reader = conn.makefile("rb")
                send = lambda text: conn.sendall(text.encode() if isinstance(text, str) else text)   # noqa: E731
            elif cmd == "LOGIN":
                parts = args.replace('"', "").split(" ")
                ok = len(parts) == 2 and parts[0] == self.user and parts[1] == self.password
                send(f"{tag} OK logged in\r\n" if ok else f"{tag} NO bad login\r\n")
            elif cmd == "LIST":
                send('* LIST (\\HasNoChildren) "/" "INBOX"\r\n'
                     '* LIST (\\HasNoChildren \\Sent) "/" "Sent"\r\n' + f"{tag} OK done\r\n")
            elif cmd in ("EXAMINE", "SELECT"):
                folder = args.strip().strip('"')
                msgs = self.folders.get(folder)
                if msgs is None or cmd == "SELECT":
                    send(f"{tag} NO not allowed\r\n")
                    continue
                send(f"* {len(msgs)} EXISTS\r\n* OK [UIDVALIDITY 1] ok\r\n{tag} OK [READ-ONLY] done\r\n")
            elif cmd == "UID SEARCH":
                msgs = self.folders.get(folder, {})
                words = args.split()
                if "BEFORE" in words:
                    found = []
                elif words[:1] == ["UID"]:
                    low = int(words[1].split(":")[0])
                    found = [u for u in msgs if u >= low] or ([max(msgs)] if msgs else [])
                elif words[:1] == ["UNSEEN"]:
                    found = [u for u, (_r, unseen) in msgs.items() if unseen]
                else:
                    found = list(msgs)
                send("* SEARCH " + " ".join(str(u) for u in sorted(found)) + f"\r\n{tag} OK done\r\n")
            elif cmd == "UID FETCH":
                msgs = self.folders.get(folder, {})
                uids = [int(x) for x in args.split(" ")[0].split(",") if x.isdigit()]
                for n, u in enumerate(uids, 1):
                    if u in msgs:
                        raw = msgs[u][0]
                        send(f"* {n} FETCH (UID {u} BODY[] {{{len(raw)}}}\r\n".encode() + raw + b")\r\n")
                send(f"{tag} OK done\r\n")
            elif cmd == "APPEND":
                size = int(args.rsplit("{", 1)[1].rstrip("}"))
                name = args.split('"')[1] if '"' in args else "Sent"
                send("+ go ahead\r\n")
                data = b""
                while len(data) < size:
                    data += reader.read(size - len(data))
                _readline(reader)                                  # the closing CRLF
                with self.lock:
                    self.appended.append((name, data))
                    self.folders.setdefault(name, {})[max(self.folders.get(name, {0: 0}), default=0) + 1] = (data, False)
                send(f"{tag} OK appended\r\n")
            elif cmd == "NOOP":
                send(f"{tag} OK done\r\n")
            elif cmd == "LOGOUT":
                send(f"* BYE\r\n{tag} OK bye\r\n")
                return
            else:
                send(f"{tag} BAD unknown\r\n")


class FakeSmtp(_Server):
    def __init__(self, certfile, keyfile, user, password):
        super().__init__(certfile, keyfile)
        self.user, self.password = user, password
        self.delivered = []          # (mail_from, [rcpt], raw)

    def handle(self, conn):
        send = lambda text: conn.sendall(text.encode())            # noqa: E731
        reader = conn.makefile("rb")
        send("220 fake ready\r\n")
        authed, mail_from, rcpts = False, "", []
        while True:
            line = _readline(reader)
            word = line.split(" ")[0].upper()
            self.record(word)
            if word in ("EHLO", "HELO"):
                send("250-fake\r\n250-STARTTLS\r\n250 AUTH PLAIN\r\n")
            elif word == "STARTTLS":
                send("220 go\r\n")
                conn = self.ctx.wrap_socket(conn, server_side=True)
                reader = conn.makefile("rb")
                send = lambda text: conn.sendall(text.encode())    # noqa: E731
            elif word == "AUTH":
                blob = base64.b64decode(line.split(" ")[-1]).split(b"\0")
                authed = blob[-2:] == [self.user.encode(), self.password.encode()]
                send("235 ok\r\n" if authed else "535 no\r\n")
            elif word == "MAIL" and authed:
                mail_from, rcpts = line.split(":", 1)[1].strip(" <>"), []
                send("250 ok\r\n")
            elif word == "RCPT" and authed:
                rcpts.append(line.split(":", 1)[1].strip(" <>"))
                send("250 ok\r\n")
            elif word == "DATA" and authed:
                send("354 end with a dot\r\n")
                body = b""
                while True:
                    row = reader.readline()
                    if row in (b".\r\n", b""):
                        break
                    body += row
                with self.lock:
                    self.delivered.append((mail_from, list(rcpts), body))
                send("250 queued\r\n")
            elif word == "QUIT":
                send("221 bye\r\n")
                return
            else:
                send("503 no\r\n")
