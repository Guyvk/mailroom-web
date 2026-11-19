"""Read-only CardDAV (slice 37): iCloud, Fastmail, Nextcloud or an own server.

Only PROPFIND, REPORT and GET are ever sent, and only through `GuardedDav`: any other method
raises before anything leaves (tests/test_import.py checks this). Private and loopback hosts
are refused unless ALLOW_PRIVATE_HOSTS=1, on every redirect hop too. The app password is used
only here, in memory, and is never logged. Messages are plain words, safe to show and store.
"""

import base64
import http.client
import re
import ssl
import urllib.parse
import xml.etree.ElementTree as ET

from . import importer
from .imap_client import ImapError, check_host

ALLOWED_METHODS = ("PROPFIND", "REPORT", "GET")
MAX_BODY = 25 * 1024 * 1024
MAX_HOPS = 4
MAX_BOOKS = 20
TIMEOUT = 30

PRESETS = {
    "icloud": ("iCloud", "https://contacts.icloud.com"),
    "fastmail": ("Fastmail", "https://carddav.fastmail.com"),
}
NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:carddav"}


class DavError(ImapError):
    """The message is safe to show the customer and to store as last_error."""


class GuardedDav:
    """The only way this module talks to a server. Anything but a read is refused."""

    def __init__(self, transport):
        self._transport = transport
        self.sent = []

    def request(self, method, url, headers=None, body=b""):
        if method not in ALLOWED_METHODS:
            raise DavError("Mailroom only reads contacts. That request was not sent.")
        self.sent.append(method)
        return self._transport(method, url, headers or {}, body)


def default_transport(username, password, allow_private=False):
    auth = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()

    def send(method, url, headers, body):
        for _ in range(MAX_HOPS):
            try:
                u = urllib.parse.urlsplit(url)
                port = u.port
            except ValueError:
                raise DavError("That server address does not look right.")
            if u.scheme != "https" and not (allow_private and u.scheme == "http"):
                raise DavError("The server address must start with https://")
            if not u.hostname:
                raise DavError("That server address does not look right.")
            try:
                check_host(u.hostname, allow_private)
            except ImapError as e:
                raise DavError(str(e))
            port = port or (443 if u.scheme == "https" else 80)
            if u.scheme == "https":
                conn = http.client.HTTPSConnection(u.hostname, port, timeout=TIMEOUT,
                                                   context=ssl.create_default_context())
            else:
                conn = http.client.HTTPConnection(u.hostname, port, timeout=TIMEOUT)
            try:
                path = (u.path or "/") + (("?" + u.query) if u.query else "")
                conn.request(method, path, body=body,
                             headers=dict(headers, Authorization=auth, **{"User-Agent": "Mailroom"}))
                resp = conn.getresponse()
                data = resp.read(MAX_BODY + 1)
                if len(data) > MAX_BODY:
                    raise DavError("That contacts account answered with too much data.")
                if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                    url = urllib.parse.urljoin(url, resp.getheader("Location"))
                    continue
                return resp.status, data
            except (OSError, http.client.HTTPException):
                raise DavError("Could not reach that contacts server.")
            finally:
                conn.close()
        raise DavError("That contacts server redirected too many times.")
    return send


def _no_doctype(*_args):
    raise DavError("That contacts server sent something Mailroom will not read.")


def _xml(data: bytes):
    """Parse a reply. A document type or entity declaration anywhere (any encoding) is refused."""
    from xml.parsers import expat
    scan = expat.ParserCreate()
    scan.StartDoctypeDeclHandler = _no_doctype
    scan.EntityDeclHandler = _no_doctype
    try:
        scan.Parse(data, True)                   # first pass: only looks for declarations
        return ET.fromstring(data)
    except (expat.ExpatError, ET.ParseError):
        raise DavError("That contacts server did not answer the way CardDAV does.")


def _href(root, path):
    el = root.find(path, NS)
    return (el.text or "").strip() if el is not None else ""


def _propfind(dav, url, depth, body):
    status, data = dav.request("PROPFIND", url, {"Depth": depth, "Content-Type": "application/xml"},
                               body.encode())
    if status in (401, 403):
        raise DavError("The server did not accept that user name and app password.")
    if status >= 400:
        raise DavError("That address is not a contacts server (CardDAV).")
    return _xml(data)


_PRINCIPAL = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>'
              '<d:current-user-principal/></d:prop></d:propfind>')
_HOME = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:carddav">'
         '<d:prop><c:addressbook-home-set/></d:prop></d:propfind>')
_BOOKS = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/>'
          '<d:displayname/></d:prop></d:propfind>')
_QUERY = ('<?xml version="1.0"?><c:addressbook-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:carddav">'
          '<d:prop><c:address-data/></d:prop></c:addressbook-query>')


def _abs(base, href):
    return urllib.parse.urljoin(base, href)


def fetch_vcards(dav: GuardedDav, base_url, limit=importer.MAX_ROWS):
    """Every vCard text the account holds (read-only). Raises DavError in plain words."""
    root = _propfind(dav, base_url, "0", _PRINCIPAL)
    principal = _href(root, ".//d:current-user-principal/d:href") or base_url
    principal = _abs(base_url, principal)
    root = _propfind(dav, principal, "0", _HOME)
    home = _abs(principal, _href(root, ".//c:addressbook-home-set/d:href") or principal)
    root = _propfind(dav, home, "1", _BOOKS)
    books = []
    for r in root.findall("d:response", NS):
        if r.find(".//d:resourcetype/c:addressbook", NS) is not None:
            books.append(_abs(home, _href(r, "d:href")))
    if not books:
        raise DavError("No address book was found in that account.")
    cards = []
    for book in books[:MAX_BOOKS]:
        status, data = dav.request("REPORT", book, {"Depth": "1", "Content-Type": "application/xml"},
                                   _QUERY.encode())
        if status >= 400:
            raise DavError("The server would not list the contacts.")
        for el in _xml(data).iter("{urn:ietf:params:xml:ns:carddav}address-data"):
            if el.text and "BEGIN:VCARD" in el.text:
                cards.append(el.text)
                if len(cards) >= limit:
                    return cards
    return cards


def import_records(url, username, password, allow_private=False, transport=None):
    """Contact records read from the account. `transport` is for tests."""
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    dav = GuardedDav(transport or default_transport(username, password, allow_private))
    cards = fetch_vcards(dav, url)
    if not cards:
        raise importer.ImportProblem("That account has no contacts to import.")
    return importer.parse_vcard("\r\n".join(cards))
