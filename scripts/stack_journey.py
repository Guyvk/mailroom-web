#!/usr/bin/env python3
"""The main journey over real HTTP against a running web + worker (see stack_check.sh).

Starts fake IMAP/SMTP servers on local sockets, then: health, sign in (link read from the
web log), add a mailbox, wait for the worker to sync, Today, open a message, Later, reply
with undo window, wait for the hand-off, export. Then checks what the fakes saw: fetching
never wrote anything; the reply produced exactly one SMTP delivery and one Sent APPEND.
Prints one line and exits 0 / 1. Only standard library; never prints mail content.
"""
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stackfakes import FakeImap, FakeSmtp, make_raw  # noqa: E402

BASE = os.environ["STACK_BASE_URL"].rstrip("/")
WEB_LOG = os.environ["STACK_WEB_LOG"]
CERT, KEY = os.environ["STACK_CERT"], os.environ["STACK_KEY"]
EMAIL, MAILBOX_USER, MAILBOX_PASS = "stack@example.com", "me@stack.example", "stack-pass-123"
SUBJECT = "Stack check question"


class Fail(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect())


def call(path, data=None):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    try:
        r = opener.open(urllib.request.Request(BASE + path, data=body), timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    return r.status if hasattr(r, "status") else r.code, r.headers, r.read().decode("utf-8", "replace")


def csrf(page):
    m = re.search(r'name="csrf_token" value="([^"]+)"', page)
    if not m:
        raise Fail("no csrf token on a page")
    return m.group(1)


def post(path, data, page_path):
    _s, _h, page = call(page_path)
    return call(path, dict(data, csrf_token=csrf(page)))


def expect(cond, reason):
    if not cond:
        raise Fail(reason)


def wait_for(fn, reason, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(1)
    raise Fail(reason)


def journey():
    now = datetime.now(timezone.utc)
    inbox = {1: (make_raw("Ada Example <ada@sender.example>", MAILBOX_USER, SUBJECT,
                          "Could you confirm the date? Thanks, Ada", now - timedelta(days=2), "s1@sender.example"), True),
             2: (make_raw("News <news@list.example>", MAILBOX_USER, "Weekly news", "Nothing to see",
                          now - timedelta(days=1), "s2@list.example"), True)}
    imap = FakeImap(CERT, KEY, MAILBOX_USER, MAILBOX_PASS, inbox)
    smtp = FakeSmtp(CERT, KEY, MAILBOX_USER, MAILBOX_PASS)
    try:
        s, _h, body = call("/health")
        expect(s == 200, "health did not answer 200")
        # sign in
        _s, _h, page = call("/login")
        s, _h, _b = call("/login", {"email": EMAIL, "csrf_token": csrf(page)})
        expect(s == 200, "sign-in request refused")
        token = wait_for(lambda: (re.findall(r"token=([\w-]+)", open(WEB_LOG, errors="replace").read()) or [None])[-1],
                         "no sign-in link appeared in the web log", 15)
        s, _h, page = call(f"/auth/verify?token={token}")
        expect(s == 200, "verify page failed")
        s, h, _b = call("/auth/verify", {"token": token, "csrf_token": csrf(page)})
        expect(s == 303, "sign-in failed")
        # connect a mailbox
        form = dict(label="Stack", imap_host="127.0.0.1", imap_port=str(imap.port), username=MAILBOX_USER,
                    password=MAILBOX_PASS, smtp_host="127.0.0.1", smtp_port=str(smtp.port))
        s, _h, out = post("/mailboxes/test", form, "/mailboxes/new")
        expect(s == 200 and '"ok":true' in out.replace(" ", ""), "Test connection did not report that it works")
        s, _h, _b = post("/mailboxes", form, "/mailboxes/new")
        expect(s == 303, f"saving the mailbox failed ({s})")
        # the worker syncs; Today shows who is waiting
        today = wait_for(lambda: (lambda r: r[2] if SUBJECT in r[2] else None)(call("/m/api/digest")),
                         "the worker did not sync the mailbox within 90 seconds")
        s, h, _b = call("/")                            # Today is the carbon-copy Digest: a shell the script fills from the JSON
        expect(s == 303 and h["Location"].startswith("/m/today"), f"Today did not lead to the Digest ({s})")
        s, _h, shell = call(h["Location"])
        expect(s == 200 and "id=\"lede\"" in shell and "/static/m/digest.js" in shell, f"Today did not open the Digest ({s})")
        mid = next((r["id"] for b in json.loads(today)["buckets"] for r in b["items"] if r["subject"] == SUBJECT), None)
        expect(mid is not None, "the Digest shows no message")
        mid = str(mid)
        s, _h, page = call(f"/messages/{mid}")
        expect(s == 200 and "confirm the date" in page, "the message did not open with its live text")
        # Later on the newsletter-free list: press it on the waiting message, then bring it back by undo
        s, h, _b = post(f"/messages/{mid}/later", {"choice": "tomorrow"}, "/mailboxes/new")
        expect(s == 303, "Later failed")
        s, _h, page = call("/m/api/digest?" + h["Location"].split("?", 1)[1])   # the undo bar comes back as a note
        action = (json.loads(page).get("note") or {}).get("action", "")
        m = re.search(r"/reminders/(\d+)/undo", action)
        expect(m is not None, "no undo was offered after Later")
        s, _h, _b = post(action, {}, "/mailboxes/new")
        expect(s == 200, "undo of Later failed")
        wait_for(lambda: SUBJECT in call("/m/api/digest")[2], "the message did not come back after undoing Later", 10)
        # reply
        text = "Yes, the 12th works.\n"
        s, _h, _b = post(f"/messages/{mid}/reply/review", {"body": text}, f"/messages/{mid}/reply")
        expect(s == 200, "reply review failed")
        s, h, _b = post(f"/messages/{mid}/reply/send", {"body": text, "confirm": "yes"}, f"/messages/{mid}/reply")
        expect(s == 303, "send was refused")
        outbox = h["Location"]
        wait_for(lambda: "A copy is in your Sent folder" in call(outbox)[2],
                 "the reply was not handed over and filed after the undo window", 60)
        expect(len(smtp.delivered) == 1, f"expected one SMTP delivery, saw {len(smtp.delivered)}")
        expect(smtp.delivered[0][1] == ["ada@sender.example"], "the reply went to the wrong recipient")
        expect(len(imap.appended) == 1 and imap.appended[0][0] == "Sent", "expected exactly one APPEND into Sent")
        # data export works
        s, h, _b = call("/data/export.zip")
        expect(s == 200 and "zip" in h.get("Content-Type", ""), "export did not download")
        # what the fakes saw
        used = {c[0] for c in imap.commands}
        bad = used - {"CAPABILITY", "STARTTLS", "LOGIN", "LIST", "EXAMINE", "UID SEARCH", "UID FETCH",
                      "LOGOUT", "APPEND", "NOOP"}
        expect(not bad, "forbidden or unknown IMAP commands seen: " + ",".join(sorted(bad)))
        expect(all(unseen for _r, unseen in imap.folders["INBOX"].values()), "a message was marked read")
        fetches = [c[1] for c in imap.commands if c[0] == "UID FETCH"]
        expect(fetches, "no FETCH was seen")
        expect(all("BODY.PEEK[" in f and not re.search(r"(?<!PEEK)BODY\[|RFC822", f) for f in fetches),
               "a FETCH was not BODY.PEEK only")
        time.sleep(7)                                   # two more worker sweeps: still exactly one delivery
        expect(len(smtp.delivered) == 1 and len(imap.appended) == 1, "a reply was sent or filed more than once")
        print("journey ok: sync, Today, open, Later, reply once with one Sent copy, export")
    finally:
        imap.close()
        smtp.close()


if __name__ == "__main__":
    try:
        journey()
    except Fail as e:
        print(f"journey failed: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"journey failed: {type(e).__name__}")
        sys.exit(1)
