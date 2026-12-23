"""Read-only IMAP. The only module that talks to a customer's mail server.

Guarantees, each tested against a fake server that records every command:
  1. a folder is only ever opened with EXAMINE (select readonly=True);
  2. messages are fetched with BODY.PEEK[], never BODY[], so \\Seen is never set;
  3. nothing here issues STORE, APPEND, COPY, MOVE, EXPUNGE or DELETE.
"""

import base64
import imaplib
import ipaddress
import re
import smtplib
import socket
import ssl

TIMEOUT = 60

SENT_NAME_CANDIDATES = [
    "sent", "sent items", "sent mail", "sent messages",
    "verzonden", "verzonden items", "verzonden berichten",
    "gesendet", "elementos enviados", "envoyés", "posta inviata",
    "enviados", "itens enviados",
]


class ImapError(Exception):
    """Carries a message that is safe to show the customer and to log."""


def check_host(host, allow_private=False):
    """Refuse hosts that resolve to loopback/private/link-local space."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise ImapError(f"cannot find a server called {host}")
    if allow_private:
        return
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ImapError("that address points inside a private network, "
                            "which is not allowed")


def _scrub(text, secret):
    text = str(text)
    if secret:
        text = text.replace(secret, "***")
    return text[:300]


def connect_imap(host, port, username, password, allow_private=False, access_token=None, timeout=TIMEOUT):
    """Connect and log in. SSL on 993, otherwise STARTTLS (never plaintext)."""
    check_host(host, allow_private)
    ctx = ssl.create_default_context()
    try:
        if port == 993:
            conn = imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=timeout)
        else:
            conn = imaplib.IMAP4(host, port, timeout=timeout)
            conn.starttls(ssl_context=ctx)
    except (OSError, ssl.SSLError, imaplib.IMAP4.error) as e:
        raise ImapError(f"could not connect to {host}:{port} ({_scrub(e, password)})")
    try:
        if access_token:                 # signed in at Microsoft or Google (XOAUTH2)
            from .msauth import xoauth2_string
            auth = xoauth2_string(username, access_token)
            conn.authenticate("XOAUTH2", lambda _challenge: auth.encode())
        else:
            conn.login(username, password)
    except imaplib.IMAP4.error as e:
        try:
            conn.logout()
        except Exception:
            pass
        raise ImapError(f"the server rejected the login ({_scrub(e, password or access_token)})")
    return conn


def test_smtp(host, port, username, password, allow_private=False, access_token=None, timeout=TIMEOUT):
    """Log in to SMTP and quit; sends nothing."""
    check_host(host, allow_private)
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            smtp = smtplib.SMTP_SSL(host, port, context=ctx, timeout=timeout)
        else:
            smtp = smtplib.SMTP(host, port, timeout=timeout)
            smtp.starttls(context=ctx)
        if access_token:
            from .msauth import xoauth2_string
            smtp.ehlo()
            smtp.auth("XOAUTH2", lambda challenge=None: xoauth2_string(username, access_token), initial_response_ok=True)
        else:
            smtp.login(username, password)
        smtp.quit()
    except (OSError, ssl.SSLError, smtplib.SMTPException) as e:
        raise ImapError(f"outgoing server {host}:{port}: {_scrub(e, password or access_token)}")


def test_connection(params, allow_private=False):
    """(ok, message) for what the customer typed, before anything is saved."""
    timeout = params.get("timeout") or TIMEOUT        # short when a server name is only being tried
    try:
        conn = connect_imap(params["imap_host"], params["imap_port"],
                            params["username"], params.get("password", ""), allow_private,
                            access_token=params.get("access_token"), timeout=timeout)
        try:
            find_sent_folder(conn)
        finally:
            try:
                conn.logout()
            except Exception:
                pass
    except ImapError as e:
        return False, f"Incoming mail: {e}"
    if params.get("smtp_host"):
        try:
            test_smtp(params["smtp_host"], params["smtp_port"],
                      params["username"], params.get("password", ""), allow_private,
                      access_token=params.get("access_token"), timeout=timeout)
        except ImapError as e:
            return False, f"Incoming mail works, but {e}"
        return True, "Incoming and outgoing mail both work."
    return True, "Incoming mail works."


# --- folders ---------------------------------------------------------------

def decode_modified_utf7(name):
    """Decode IMAP's modified UTF-7 (RFC 3501 5.1.3): &AOk- -> e-acute."""
    if "&" not in name:
        return name
    out, i = [], 0
    while i < len(name):
        char = name[i]
        if char != "&":
            out.append(char)
            i += 1
            continue
        end = name.find("-", i + 1)
        if end == -1:
            out.append(name[i:])
            break
        chunk = name[i + 1:end]
        if chunk == "":
            out.append("&")
        else:
            try:
                padded = chunk.replace(",", "/")
                padded += "=" * (-len(padded) % 4)
                out.append(base64.b64decode(padded).decode("utf-16-be"))
            except Exception:
                out.append(name[i:end + 1])
        i = end + 1
    return "".join(out)


def _parse_list_line(raw):
    name = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    match = re.search(r'\(([^)]*)\)\s+("[^"]*"|NIL)\s+(.*)$', name)
    if not match:
        wire = name.strip().strip('"')
        return set(), wire, decode_modified_utf7(wire)
    flags = {f.lower() for f in match.group(1).split()}
    wire = match.group(3).strip().strip('"')
    return flags, wire, decode_modified_utf7(wire)


def find_sent_folder(conn):
    """Find the Sent folder by evidence: the \\Sent flag (RFC 6154), then
    well-known names. Raises rather than silently returning nothing."""
    typ, data = conn.list()
    if typ != "OK":
        raise ImapError("the server would not list its folders")
    folders = [_parse_list_line(raw) for raw in data if raw]
    for flags, wire, display in folders:
        if "\\sent" in flags:
            return wire
    by_display = {display.lower(): wire for _f, wire, display in folders}
    for candidate in SENT_NAME_CANDIDATES:
        if candidate in by_display:
            return by_display[candidate]
    for display, wire in by_display.items():
        if re.sub(r"^inbox[./]", "", display) in SENT_NAME_CANDIDATES:
            return wire
    raise ImapError("could not tell which folder holds your sent mail "
                    "(looked for a Sent flag and common names)")


# --- reading ---------------------------------------------------------------

def examine(conn, folder):
    """Open a folder read-only. Returns its UIDVALIDITY as a string."""
    typ, data = conn.select(f'"{folder}"', readonly=True)
    if typ != "OK":
        raise ImapError(f"cannot open folder {folder!r}")
    validity = None
    try:
        _t, v = conn.response("UIDVALIDITY")
        if v and v[0]:
            validity = v[0].decode() if isinstance(v[0], bytes) else str(v[0])
    except Exception:
        pass
    return validity or ""


def uid_search(conn, *criteria):
    typ, data = conn.uid("SEARCH", None, *criteria)
    if typ != "OK":
        raise ImapError("search failed")
    if not data or not data[0]:
        return []
    return [int(x) for x in data[0].split()]


def fetch_peek(conn, uids):
    """BODY.PEEK[] only. Returns {uid: raw_bytes}."""
    uid_set = ",".join(str(u) for u in uids)
    typ, data = conn.uid("FETCH", uid_set, "(UID BODY.PEEK[])")
    if typ != "OK":
        raise ImapError("fetch failed")
    out = {}
    for item in data:
        if not isinstance(item, tuple) or len(item) < 2:
            continue
        m = re.search(r"UID (\d+)", item[0].decode("ascii", "replace"))
        if m:
            out[int(m.group(1))] = item[1]
    return out


def fetch_message(conn, folder, uid, expected_validity=None):
    """Read one message live: EXAMINE + BODY.PEEK[]. Returns raw bytes.
    Raises ImapError if the folder was renumbered or the message is gone."""
    validity = examine(conn, folder)
    if expected_validity and validity and validity != expected_validity:
        raise ImapError("this mailbox was reorganised; wait for the next sync")
    got = fetch_peek(conn, [uid])
    if uid not in got:
        raise ImapError("this message is no longer in the mailbox")
    return got[uid]
