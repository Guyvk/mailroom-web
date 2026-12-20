"""b12 and b13: the Digest is cheaper (a small status call, one loaded list per request, the "filed because" reason sent
with the rows, contacts scanned after a sync, page scripts kept by the browser) and shows exactly the same data.
Tests compare the new result with the old way of working. No network."""
import json
import re
from datetime import timedelta

from sqlalchemy import event, select

from mailroom_web import carbon, classify, today
from mailroom_web import release as release_mod
from mailroom_web.models import Message, User, utcnow
from mailroom_web.tenant import TenantScope

from .helpers import make_mailbox
from .test_today import add


def scope_of(site, db, email="owner@example.com"):
    return TenantScope(db, db.scalar(select(User).where(User.email == email)), site.settings, site.box)


def seeded(site, email="owner@example.com"):
    """A mailbox with every way a message can be filed: waiting on you, list mail, a moved sender, a category rule."""
    c = site.login(email)
    u, mb = make_mailbox(site, email=email)
    ids = {
        "waiting": add(site, u, mb, "ann@acme.example", 2, "Quote for the spring catalogue"),
        "waiting2": add(site, u, mb, "ben@acme.example", 4, "Can you call me"),
        "news": add(site, u, mb, "news@letters.example", 1, "This week in print", bulk=True, known=False),
        "money": add(site, u, mb, "billing@shop.example", 1, "Invoice 0042 is due", known=False, bulk=True),
        "moved": add(site, u, mb, "zed@zed.example", 1, "Hello", known=False, bulk=True),
        "ruled": add(site, u, mb, "rule@rules.example", 1, "Gig on Friday", known=False, bulk=True),
        "other": add(site, u, mb, "who@else.example", 3, "Hi there", known=False, bulk=True),
    }
    with site.factory() as db:
        s = scope_of(site, db, email)
        s.set_pile(ids["moved"], "money")
        cat, _ = s.create_category("Gigs", "#112233")
        s.add_rule(cat.id, "subject_contains", "gig")
        db.commit()
    return c, ids


def old_filed_here(scope, msg, now):
    """The way it was worked out before b13 (copied from tenant.py as it stood): the whole Digest built for one message."""
    from mailroom_web import categories as cat_mod, digest
    if msg.direction != "inbox":
        return None
    key = scope._thread_key_of(msg)
    data = today.build_today(scope, now)
    for r in list(data["waiting"]) + list(data["back"]):
        if r.key == key:
            first = next((c for c in scope.categories() if c.kind == "needs_you"), None)
            return {"bucket": first.name if first else "Needs you", "reason": "the newest message is from a person and nobody has answered it"}
    labels = {mb.id: mb.label for mb in scope.mailboxes()}
    cb, why = classify.classify(msg.from_addr, msg.subject, msg.preview, msg.bulk)
    row = digest._row(msg, labels, cb, why)
    b = scope.sorter().bucket_for(row)
    names = {cat_mod.bid(c): c.name for c in scope.categories()}
    if (msg.from_addr or "").lower() in scope.pile_rules():
        why = "you moved mail from this sender here"
    elif b != cb:
        why = "one of your own bucket rules puts it here"
    return {"bucket": names.get(b, b), "reason": why}


def all_rows(d):
    return [r for b in d["buckets"] for r in b["items"]] + d["later_items"]


# --- b13: the reason it is filed there travels with the rows ----------------------------------------------------------

def test_every_row_carries_the_same_filed_because_as_the_old_way(site):
    c, ids = seeded(site)
    d = c.get("/m/api/digest").json()
    rows = {r["id"]: r for r in all_rows(d)}
    assert set(ids.values()) <= set(rows), "every seeded message is on the Digest"
    reasons = set()
    with site.factory() as db:
        s = scope_of(site, db)
        for mid in ids.values():
            want = old_filed_here(s, s.message(mid), utcnow())
            assert rows[mid]["filed"] == want, mid
            reasons.add(want["reason"])
    assert {"the newest message is from a person and nobody has answered it", "you moved mail from this sender here",
            "one of your own bucket rules puts it here"} <= reasons


def test_opening_a_message_can_leave_the_reason_to_the_row_and_still_gives_it_by_default(site):
    c, ids = seeded(site)
    mid = ids["moved"]
    assert c.get(f"/m/api/messages/{mid}").json()["filed"]["reason"] == "you moved mail from this sender here"
    assert c.get(f"/m/api/messages/{mid}?filed=row").json()["filed"] is None
    full = count_message_selects(site, lambda: c.get(f"/m/api/messages/{mid}"))
    light = count_message_selects(site, lambda: c.get(f"/m/api/messages/{mid}?filed=row"))
    assert light < full                                      # the lighter call does not read every message to build the Digest


def test_a_message_of_someone_else_is_still_a_404_and_rows_hold_only_own_mail(site):
    c, ids = seeded(site)
    other = site.login("other@example.com")
    assert other.get(f"/m/api/messages/{ids['waiting']}?filed=row").status_code == 404
    d = other.get("/m/api/digest").json()
    assert all_rows(d) == []


# --- b12: one loaded list per request, same Digest ---------------------------------------------------------------------

def count_message_selects(site, fn):
    engine = site.factory.kw["bind"]
    seen = []

    def spy(conn, cursor, statement, *a):
        if statement.lstrip().upper().startswith("SELECT") and re.search(r"SELECT messages\.id", statement):
            seen.append(statement)
    event.listen(engine, "before_cursor_execute", spy)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", spy)
    return len(seen)


def test_the_digest_loads_each_kind_of_mail_once_and_shows_the_same(site):
    c, ids = seeded(site)
    site.worker_scan()
    c = _with(site, c)
    with site.factory() as db:
        s = scope_of(site, db)
        boxes = s.mailboxes()
        data = today.build_today(s, utcnow())
        old = carbon.digest_json(s, data, boxes)                     # no reuse: how it always worked
    before = count_message_selects(site, lambda: c.get("/m/api/digest"))
    assert before <= 2, "inbox and sent are each loaded once"
    new = c.get("/m/api/digest").json()
    old = json.loads(json.dumps(old, default=str))
    for key in old:
        assert new[key] == old[key], key
    with site.factory() as db:                                       # and the old way did load them several times
        s = scope_of(site, db)
        boxes = s.mailboxes()
        n = count_message_selects(site, lambda: carbon.digest_json(s, today.build_today(s, utcnow()), boxes))
    assert n > before


# --- b12: the small status call ----------------------------------------------------------------------------------------

def test_status_call_is_small_signed_in_only_and_changes_when_a_sync_stored_mail(site):
    assert site.client().get("/m/api/digest/status").status_code in (303, 401)
    c, ids = seeded(site)
    r = c.get("/m/api/digest/status")
    assert r.status_code == 200 and set(r.json()) == {"checking", "reading", "stamp"} and len(r.content) < 200
    assert r.headers["cache-control"] == "no-store"
    assert c.get("/m/api/digest").json()["stamp"] == r.json()["stamp"]
    u = [x for x in range(1)] and None
    with site.factory() as db:
        uid, mb = db.scalar(select(User).where(User.email == "owner@example.com")).id, db.scalars(select(Message)).first().mailbox_id
    add(site, uid, mb, "new@new.example", 0, "Fresh", known=False)
    assert c.get("/m/api/digest/status").json()["stamp"] != r.json()["stamp"]
    other = site.login("other2@example.com")                         # someone else's mail never changes my stamp
    assert other.get("/m/api/digest/status").json()["stamp"] != r.json()["stamp"]
    assert other.get("/m/api/digest/status").json() == {"checking": 0, "reading": 0, "stamp": other.get("/m/api/digest/status").json()["stamp"]}


def test_status_says_a_mailbox_is_still_being_read(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    s = c.get("/m/api/digest/status").json()
    assert s["reading"] == 1


# --- b13: contacts are scanned after a sync, not on a look ---------------------------------------------------------------

def put_two_way(site, u, mb, addr, name):
    for direction, days in (("inbox", 5), ("sent", 4)):
        with site.factory() as db:
            n = db.query(Message).count() + 5000
            db.add(Message(user_id=u, mailbox_id=mb, direction=direction, uid=n, thread_id=f"t{n}",
                           from_addr=addr if direction == "inbox" else "me@example.com", from_name=name if direction == "inbox" else "",
                           to_json=json.dumps([{"name": name, "email": "me@example.com" if direction == "inbox" else addr}]),
                           subject="Quote" if direction == "inbox" else "Re: Quote", date=utcnow() - timedelta(days=days)))
            db.commit()


def contacts_of(client):
    return sorted((x["email"], x["name"]) for x in client.get("/m/api/contacts").json()["contacts"])


def test_a_look_scans_nothing_and_the_worker_scan_gives_what_a_look_used_to(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    put_two_way(site, u, mb, "pat@x.org", "Pat Doe")
    plain = site.client(scan=False)
    plain.cookies.update(c.cookies)
    assert contacts_of(plain) == []                                   # a look no longer reads every message
    # the same mail, the old way (scan on the look) in a second account, for comparison
    site2 = type(site)()
    c2 = site2.login("owner@example.com")
    u2, mb2 = make_mailbox(site2)
    put_two_way(site2, u2, mb2, "pat@x.org", "Pat Doe")
    with site2.factory() as db:
        scope_of(site2, db).sync_contacts()
    want = contacts_of(site2.client(scan=False).__class__ and _with(site2, c2))
    # the new way: the worker's scan after a sync
    from mailroom_web import worker
    assert worker.scan_contacts(site.factory, site.settings, site.box, {u}) == 1
    assert contacts_of(plain) == want == [("pat@x.org", "Pat Doe")]
    a, b = plain.get("/m/api/contacts").json(), _with(site2, c2).get("/m/api/contacts").json()
    strip = lambda d: [{k: v for k, v in x.items() if k not in ("id", "last", "ago")} for x in d["contacts"]]
    assert strip(a) == strip(b)


def _with(site, c):
    return site.plain(c)


def test_the_worker_pass_scans_after_a_sync_and_never_for_the_demo_or_someone_elses_account(site):
    from mailroom_web import worker
    from .test_sync import basic_server  # noqa: F401
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    put_two_way(site, u, mb, "pat@x.org", "Pat Doe")
    assert worker.scan_contacts(site.factory, site.settings, site.box, {u, 987654}) == 1       # an unknown id is skipped quietly
    plain = _with(site, c)
    assert contacts_of(plain) == [("pat@x.org", "Pat Doe")]
    b = site.login("bee@example.com")
    assert contacts_of(_with(site, b)) == []


# --- b13: the page scripts -----------------------------------------------------------------------------------------------

def test_scripts_with_a_release_in_the_address_may_be_kept_and_nothing_else(site):
    c, ids = seeded(site)
    v = release_mod.release()
    js = c.get(f"/static/m/digest.js?v={v}")
    assert js.status_code == 200 and js.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert "cache-control" not in c.get("/static/m/digest.js").headers          # no version in the address: never kept
    css = c.get(f"/static/style.css?v={v}")
    assert css.headers["cache-control"] == "private, max-age=31536000, immutable"
    for path in ("/m/today", "/m/api/digest", "/m/api/digest/status", "/m/api/contacts", "/settings", f"/m/api/messages/{ids['waiting']}"):
        cc = c.get(path).headers.get("cache-control", "")
        assert "immutable" not in cc and "max-age=31536000" not in cc, path
    page = c.get("/m/today").text
    assert f"/static/m/digest.js?v={v}" in page and "&w=1" not in page


def test_a_user_with_their_own_words_never_has_their_scripts_kept(site):
    c, ids = seeded(site)
    r = site.post(c, "/settings/prefs", {"w_contact": "Person", "w_contacts": "People", "start_tab": "today"})
    assert r.status_code in (200, 303), r.text[:300]
    v = release_mod.release()
    page = c.get("/m/today").text
    assert f"/static/m/digest.js?v={v}&w=1" in page               # the address says: this copy is private
    js = c.get(f"/static/m/digest.js?v={v}&w=1")
    assert js.headers["cache-control"] == "private, no-store"
    assert "People" in js.text or "Person" in js.text
    plain_user = site.login("plain@example.com")
    assert "&w=1" not in plain_user.get("/m/today").text
