"""Measures the Digest status check, the Digest list, opening one message, the CRM and a page script on an
invented mailbox of about 5,000 messages (nothing real, no network). Not a test: run with
`venv/bin/python -m tests.bench_b12_b13 [messages]`. Prints medians in milliseconds and sizes in bytes."""
import random
import statistics
import sys
import time
from datetime import timedelta

from mailroom_web import worker
from mailroom_web.models import Message, utcnow

from .conftest import Site
from .fakeimap import FakeServer, make_raw

ME = "me@example.com"


def build(total=5000, seed=7):
    rnd = random.Random(seed)
    site = Site()
    site.imap = FakeServer()
    c = site.login(ME)
    site.add_mailbox(c, username=ME)
    now = utcnow()
    people = [f"person{i}@client{i % 40}.example" for i in range(300)]
    lists = [f"news{i}@letters{i}.example" for i in range(30)]
    uid_in = uid_out = 0
    for n in range(total):
        days = rnd.random() ** 2 * 360                      # most mail is recent, some a year old
        date = now - timedelta(days=days, minutes=rnd.randint(0, 600))
        if rnd.random() < 0.16:                              # a reply the user wrote
            uid_out += 1
            who = rnd.choice(people[:150])
            site.imap.add("Sent", uid_out, make_raw(f"Me <{ME}>", who, f"Re: Project {n % 400}", "Thanks, noted.\n\nMe", date,
                                                    message_id=f"o{n}@x.example", in_reply_to=f"i{max(0, n - 3)}@x.example"), date)
        else:
            uid_in += 1
            bulk = rnd.random() < 0.3
            who = rnd.choice(lists) if bulk else rnd.choice(people)
            extra = {"List-Unsubscribe": "<https://letters.example/u>", "Precedence": "bulk"} if bulk else None
            site.imap.add("INBOX", uid_in, make_raw(f"Sender <{who}>", ME, f"Project {n % 400} update {n}", "Hello,\n\nA line of text.\n\nBye",
                                                    date, message_id=f"i{n}@x.example", extra=extra), date)
    t = time.perf_counter()
    for _ in range(12):                                      # a sync reads a bounded batch; repeat until everything is in
        worker.sweep(site.factory, site.settings, site.box, site.imap.connect, force=True, now=now)
    print(f"built {total} messages in {time.perf_counter() - t:.1f}s")
    plain = site.client(scan=False) if "scan" in site.client.__code__.co_varnames else site.client()
    plain.cookies.update(c.cookies)          # a look that scans nothing: the app's own behaviour, not the test stand-in
    return site, plain


def median_ms(fn, runs=5):
    out = []
    for _ in range(runs):
        t = time.perf_counter()
        r = fn()
        out.append((time.perf_counter() - t) * 1000)
    return statistics.median(out), r


def main(total=5000):
    site, c = build(total)
    with site.factory() as db:
        n = db.query(Message).count()
        inbox_id = db.query(Message).filter(Message.direction == "inbox").order_by(Message.date.desc()).first().id
    print(f"stored messages: {n}")
    results = {}
    for name, url in [("digest list /m/api/digest", "/m/api/digest"),
                      ("status check /m/api/digest/status", "/m/api/digest/status"),
                      ("open one message, reason built there (the old call)", f"/m/api/messages/{inbox_id}"),
                      ("open one message, reason from the row (the page now)", f"/m/api/messages/{inbox_id}?filed=row"),
                      ("CRM list /m/api/contacts", "/m/api/contacts")]:
        site.imap = site.imap
        ms, r = median_ms(lambda: c.get(url))
        results[name] = (ms, r.status_code, len(r.content))
        print(f"{name}: {ms:.0f} ms (status {r.status_code}, {len(r.content)} bytes)")
    from mailroom_web import release
    r = c.get("/static/m/digest.js")
    print("page script, no version in the address: bytes", len(r.content), "cache-control:", r.headers.get("cache-control"))
    r = c.get("/static/m/digest.js?v=" + release.release())
    print("page script, with the release in the address: cache-control:", r.headers.get("cache-control"))
    r = c.get("/m/today")
    print("page shell cache-control:", r.headers.get("cache-control"))
    return results


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 5000)
