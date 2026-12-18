"""Where does the mail of this domain live? (simple start a5)

When someone types a work address (nora@studio-vale.example) the Connect page opens the Gmail or Microsoft
form by itself, or fills in the servers a provider publishes. Rules, each with a test:

  * Only the DOMAIN leaves the server (never the address, never the local part).
  * Two fixed places only, named in `ALLOWED_HOSTS`: a public DNS-over-HTTPS resolver (the domain's MX records)
    and the Thunderbird provider settings database. Nothing is ever fetched from a host the typed domain
    controls (no autoconfig.<domain>, no MX host, no redirect): the domain is only ever a query string.
  * HTTPS only, no redirects, a hard time budget for the whole lookup, a size cap on every answer.
  * Names that are private or local (IP numbers, .local, .internal, no dot...) are never asked about and never
    accepted from an answer. Connecting later still goes through the normal private-host check.
  * Any failure means "no answer": the page falls back to today's form. It never blocks or errors the page.
  * Nothing is logged (not even the domain).
Tests inject `http`; they never use the network.
"""

import ipaddress
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass

DOH_URL = "https://cloudflare-dns.com/dns-query"
ISPDB_URL = "https://autoconfig.thunderbird.net/v1.1/"
ALLOWED_HOSTS = frozenset({"cloudflare-dns.com", "autoconfig.thunderbird.net"})
BUDGET = 2.0                 # seconds for the whole lookup
MAX_BYTES = 32 * 1024
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_LOCAL_ENDS = (".local", ".localhost", ".internal", ".lan", ".home", ".corp", ".intranet", ".private",
               ".test", ".invalid", ".onion", ".arpa")

# MX host suffix (with the leading dot) -> the provider form to open
_MX_PROVIDERS = (
    (".google.com", "gmail"), (".googlemail.com", "gmail"),
    (".mail.protection.outlook.com", "microsoft"), (".outlook.com", "microsoft"),
    (".messagingengine.com", "fastmail"), (".icloud.com", "icloud"), (".yahoodns.net", "yahoo"),
)


@dataclass(frozen=True)
class Found:
    """`provider` is a key of providers.PROVIDERS; or the servers a provider publishes (provider "other")."""
    provider: str
    imap_host: str = ""
    imap_port: int = 993
    smtp_host: str = ""
    smtp_port: int = 587


def clean_domain(domain):
    """The domain as it may be asked about, or None. Never an IP number, never a local name."""
    d = (domain or "").strip().lower().rstrip(".")
    if not d or len(d) > 253 or "@" in d or "/" in d or ":" in d:
        return None
    try:
        d = d.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    labels = d.split(".")
    if len(labels) < 2 or not all(_LABEL.match(x) for x in labels) or labels[-1].isdigit():
        return None
    if ("." + d).endswith(_LOCAL_ENDS):
        return None
    try:
        ipaddress.ip_address(d)
        return None
    except ValueError:
        return d


def _public_host(host):
    h = (host or "").strip().lower().rstrip(".")
    return clean_domain(h) if h and "%" not in h else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def fetch_https(url, headers, timeout, limit=MAX_BYTES):
    """The real transport: https to one of ALLOWED_HOSTS only, no redirects, size capped; None on any failure."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS or parts.username or parts.port not in (None, 443):
        return None
    try:
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
            if r.status != 200:
                return None
            data = r.read(limit + 1)
            return data if len(data) <= limit else None
    except Exception:                       # timeouts, DNS, TLS, 3xx/4xx/5xx: all the same, "no answer"
        return None


real_transport = fetch_https       # the tests replace `fetch_https` by a trap; this is the one they may exercise on purpose


def _mx_hosts(domain, http, timeout):
    url = DOH_URL + "?" + urllib.parse.urlencode({"name": domain, "type": "MX"})
    raw = http(url, {"Accept": "application/dns-json"}, timeout)
    if not raw:
        return []
    try:
        answers = json.loads(raw).get("Answer") or []
    except (ValueError, AttributeError):
        return []
    hosts = []
    for a in answers[:10]:
        if isinstance(a, dict) and a.get("type") == 15 and isinstance(a.get("data"), str):
            host = a["data"].split()[-1].strip().lower().rstrip(".")
            if host and len(host) <= 253:
                hosts.append(host)
    return hosts


def provider_from_mx(hosts):
    for h in hosts:
        for suffix, key in _MX_PROVIDERS:
            if h.endswith(suffix):
                return key
    return None


def parse_ispdb(raw):
    """The servers a Thunderbird provider settings file publishes, or None. Plain XML with no DOCTYPE or entities."""
    if not raw or len(raw) > MAX_BYTES or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    prov = root.find("emailProvider")
    if prov is None:
        return None

    def server(kind):
        for s in prov.findall(kind + "Server"):
            if s.get("type") == ("imap" if kind == "incoming" else "smtp"):
                host = _public_host((s.findtext("hostname") or ""))
                try:
                    port = int(s.findtext("port") or 0)
                except ValueError:
                    port = 0
                if host and 1 <= port <= 65535 and (s.findtext("socketType") or "").upper() in ("SSL", "STARTTLS"):
                    return host, port, (s.findtext("socketType") or "").upper()
        return None
    imap = server("incoming")
    if imap is None or imap[2] != "SSL":        # the connector speaks IMAP over TLS from the first byte
        return None
    smtp = server("outgoing")
    return Found("other", imap[0], imap[1], smtp[0] if smtp else "", smtp[1] if smtp else 587)


_cache = {}
_lock = threading.Lock()
CACHE_SECONDS, CACHE_MAX = 3600, 500


def lookup(domain, http=None, now=time.monotonic):
    """A `Found` for this domain, or None (unknown, private, slow, failed): then today's form is shown."""
    d = clean_domain(domain)
    if d is None:
        return None
    t0 = now()
    with _lock:
        hit = _cache.get(d)
        if hit and t0 - hit[0] < (CACHE_SECONDS if hit[1] else 300):
            return hit[1]
    http = http or fetch_https
    result = None
    try:
        key = provider_from_mx(_mx_hosts(d, http, BUDGET))
        if key:
            result = Found(key)
        else:
            left = BUDGET - (now() - t0)
            if left > 0.2:
                raw = http(ISPDB_URL + urllib.parse.quote(d, safe=""), {"Accept": "application/xml"}, left)
                result = parse_ispdb(raw)
    except Exception:
        result = None
    with _lock:
        if len(_cache) >= CACHE_MAX:
            _cache.clear()
        _cache[d] = (t0, result)
    return result


def clear_cache():
    with _lock:
        _cache.clear()
