"""Google Contacts sign-in (slice 37): OAuth (authorization code + PKCE), People API,
scope `contacts.readonly` only. Hidden until GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are
set. The access token is used once during the callback and never stored; nothing is logged.
Built against a fake `http` in tests.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from . import importer

SCOPE = "https://www.googleapis.com/auth/contacts.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
PEOPLE_URL = "https://people.googleapis.com/v1/people/me/connections"
FIELDS = "names,emailAddresses,phoneNumbers,organizations,urls,addresses,biographies,memberships"


class GoogleError(Exception):
    """The message is safe to show the customer."""


def _default_http(method, url, form=None, token=None):
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if form is not None:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"error": "http_error"}
    except (OSError, ValueError):
        return {"error": "unreachable"}


class GoogleClient:
    def __init__(self, settings, http=None):
        self.s = settings
        self.http = http or _default_http

    def authorize_url(self, state, challenge, redirect_uri):
        return AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": self.s.google_client_id, "response_type": "code", "redirect_uri": redirect_uri,
            "scope": SCOPE, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "online", "prompt": "select_account"})

    def access_token(self, code, verifier, redirect_uri):
        out = self.http("POST", TOKEN_URL, {
            "client_id": self.s.google_client_id, "client_secret": self.s.google_client_secret,
            "code": code, "code_verifier": verifier, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri})
        if not isinstance(out, dict) or not out.get("access_token"):
            raise GoogleError("Google did not accept the sign-in. Try again.")
        if SCOPE not in str(out.get("scope", SCOPE)).split():
            raise GoogleError("Google did not give read access to your contacts. Try again and "
                              "allow it.")
        return out["access_token"]

    def connections(self, token, limit=importer.MAX_ROWS):
        people, page = [], ""
        while len(people) < limit:
            q = {"personFields": FIELDS, "pageSize": "1000"}
            if page:
                q["pageToken"] = page
            out = self.http("GET", PEOPLE_URL + "?" + urllib.parse.urlencode(q), None, token)
            if not isinstance(out, dict) or "error" in out:
                raise GoogleError("Google would not share the contacts. Try again.")
            people += out.get("connections", [])
            page = out.get("nextPageToken", "")
            if not page:
                break
        return people[:limit]


def _first(items, key):
    if not items:
        return ""
    return " ".join(str((items[0] or {}).get(key, "")).split())


def records(people):
    """Contact records from People API connections."""
    recs = []
    for n, p in enumerate(people, 1):
        names = p.get("names") or []
        emails = [e.get("value", "") for e in p.get("emailAddresses") or []]
        org = (p.get("organizations") or [{}])[0]
        adr = (p.get("addresses") or [{}])[0]
        tags = [m["contactGroupMembership"]["contactGroupId"] for m in p.get("memberships") or []
                if "contactGroupMembership" in m and m["contactGroupMembership"].get("contactGroupId")
                not in (None, "myContacts")]
        recs.append(importer.clean_record({
            "name": _first(names, "displayName"),
            "emails": importer.emails_in(" ".join(emails)),
            "phone": " / ".join(x.get("value", "") for x in p.get("phoneNumbers") or []),
            "org_name": org.get("name", ""), "job_title": org.get("title", ""),
            "links": "\n".join(x.get("value", "") for x in p.get("urls") or []),
            "location": ", ".join(x for x in (adr.get("city", ""), adr.get("country", "")) if x),
            "tags": ", ".join(t for t in tags if not t.startswith("contactGroups/")),
            "notes": _first(p.get("biographies"), "value"), "row": n}))
    if not recs:
        raise importer.ImportProblem("Your Google account has no contacts to import.")
    return recs
