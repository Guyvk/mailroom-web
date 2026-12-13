"""Contacts (slice 31): who becomes a contact, the card, edit/merge/hide with undo,
tenant isolation, export and delete-everything."""
import io
import json
import zipfile
from datetime import timedelta

from sqlalchemy import select

from mailroom_web.models import Contact, ContactEmail, ContactMerge, Message, User, utcnow
from mailroom_web.tenant import TenantScope

from .helpers import first, first_id, make_mailbox, rows, the

_n = [1000]


def msg(site, u, mb, direction, addr, name="", days=3, subject="Hello", bulk=False, thread=None):
    _n[0] += 1
    with site.factory() as db:
        if direction == "inbox":
            kw = dict(from_addr=addr, from_name=name, to_json=json.dumps([{"name": "", "email": "me@example.com"}]))
        else:
            kw = dict(from_addr="me@example.com", from_name="",
                      to_json=json.dumps([{"name": name, "email": addr}]))
        m = Message(user_id=u, mailbox_id=mb, direction=direction, uid=_n[0], thread_id=thread or f"t{_n[0]}",
                    subject=subject, date=utcnow() - timedelta(days=days), bulk=bulk, **kw)
        db.add(m)
        db.commit()
        return m.id


def scope(site, db, email="owner@example.com"):
    return TenantScope(db, first(db, User, email=email), site.settings, site.box)


def seed(site):
    u, mb = make_mailbox(site)
    msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 5, "Quote")
    msg(site, u, mb, "sent", "pat@x.org", "Pat Doe", 4, "Re: Quote")
    msg(site, u, mb, "inbox", "news@shop.com", "Shop", 5, "Sale", bulk=True)
    msg(site, u, mb, "sent", "news@shop.com", "Shop", 4, "Re: Sale")
    msg(site, u, mb, "inbox", "noreply@bank.com", "Bank", 5, "Statement")
    msg(site, u, mb, "sent", "noreply@bank.com", "Bank", 4, "Re: Statement")
    msg(site, u, mb, "inbox", "once@y.org", "Once Only", 2, "Hi")        # one way only
    msg(site, u, mb, "sent", "lee@y.org", "Lee Roe", 2, "Hi Lee")         # one way only
    return u, mb


def test_only_real_two_way_exchanges_become_contacts(site):
    c = site.login("owner@example.com")
    seed(site)
    page = c.get("/contacts").text
    assert "Pat Doe" in page
    for no in ("news@shop.com", "noreply@bank.com", "once@y.org", "lee@y.org", "me@example.com"):
        assert no not in page
    with site.factory() as db:
        pat = first(db, Contact, email="pat@x.org")
        assert (pat.msg_in, pat.msg_out, pat.kind) == (1, 1, "person")
        assert pat.first_contact is not None and pat.last_contact >= pat.first_contact
    # a second visit adds nothing new
    c.get("/contacts")
    with site.factory() as db:
        assert len(db.scalars(select(Contact)).all()) == 1


def test_search_filter_sort(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    msg(site, u, mb, "inbox", "ann@acme.com", "Ann Ray", 9, "A")
    msg(site, u, mb, "sent", "ann@acme.com", "Ann Ray", 8, "Re: A")
    page = c.get("/contacts?q=acme").text
    assert "Ann Ray" in page and "Pat Doe" not in page
    page = c.get("/contacts?q=pat@x").text
    assert "Pat Doe" in page and "Ann Ray" not in page
    both = c.get("/contacts").text
    assert both.index("Pat Doe") < both.index("Ann Ray")            # latest contact first
    both = c.get("/contacts?sort=name").text
    assert both.index("Ann Ray") < both.index("Pat Doe")
    with site.factory() as db:
        cid = first_id(db, Contact, email="ann@acme.com")
    site.post(c, f"/contacts/{cid}/edit", {"name": "Ann Ray", "kind": "organisation", "tags": "client, vip"})
    assert "Ann Ray" in c.get("/contacts?kind=organisation").text
    assert "Pat Doe" not in c.get("/contacts?kind=organisation").text
    assert "Pat Doe" not in c.get("/contacts?tag=vip").text and "Ann Ray" in c.get("/contacts?tag=vip").text


def test_card_shows_waiting_conversations_and_latest(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    msg(site, u, mb, "sent", "pat@x.org", "Pat Doe", 9, "Old")
    msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 8, "Older")
    waiting = msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 2, "Please answer")
    c.get("/contacts")
    with site.factory() as db:
        cid = db.scalar(select(Contact.id))
    page = c.get(f"/contacts/{cid}").text
    assert "Waiting on you" in page and "Please answer" in page and f"/messages/{waiting}" in page
    assert "Older" in page and "waiting 2 days" in page
    # sender links to the card from the message view and from Today
    assert f'/contacts/{cid}"' in c.get(f"/messages/{waiting}").text
    assert f'/contacts/{cid}"' in c.get("/").text


def test_edit_with_undo_and_safe_links(site):
    c = site.login("owner@example.com")
    seed(site)
    c.get("/contacts")
    with site.factory() as db:
        cid = db.scalar(select(Contact.id))
    form = {
        "name": "Patricia Doe", "kind": "person", "org_name": "Acme", "job_title": "CEO", "phone": "123",
        "links": "https://acme.com\njavascript:alert(1)\nftp://x", "tags": "a, A, b", "notes": "Met in May",
        "follow_up": "Call", "location": "Lisbon"}
    assert site.post(c, f"/contacts/{cid}/edit", form).status_code == 422     # unsafe lines are refused by name, never kept
    form["links"] = "https://acme.com"
    r = site.post(c, f"/contacts/{cid}/edit", form)
    assert r.status_code == 303 and "edit=" in r.headers["location"]
    page = c.get(r.headers["location"]).text
    assert "Patricia Doe" in page and "Met in May" in page and "Undo" in page
    assert "javascript:" not in page and "ftp://" not in page and 'href="https://acme.com"' in page
    with site.factory() as db:
        assert db.scalar(select(Contact)).tags == "a, b"
    undo = [x for x in page.split('"') if x.startswith("/contacts/edits/")][0]
    site.post(c, undo, {})
    page = c.get(f"/contacts/{cid}").text
    assert "Patricia Doe" not in page and "Met in May" not in page and "Pat Doe" in page
    assert site.post(c, undo, {}).status_code == 404          # spent


def test_organisation_link(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    msg(site, u, mb, "inbox", "ann@acme.com", "Acme", 9)
    msg(site, u, mb, "sent", "ann@acme.com", "Acme", 8)
    c.get("/contacts")
    with site.factory() as db:
        org = first_id(db, Contact, email="ann@acme.com")
        pat = first_id(db, Contact, email="pat@x.org")
    site.post(c, f"/contacts/{org}/edit", {"name": "Acme", "kind": "organisation"})
    site.post(c, f"/contacts/{pat}/edit", {"name": "Pat Doe", "org_name": "acme"})
    assert f'href="/contacts/{org}"' in c.get(f"/contacts/{pat}").text


def test_not_a_contact_hides_and_is_not_added_again_and_undo(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    c.get("/contacts")
    with site.factory() as db:
        cid = db.scalar(select(Contact.id))
    r = site.post(c, f"/contacts/{cid}/hide", {})
    page = c.get(r.headers["location"]).text
    assert "Pat Doe" not in page and "Undo" in page
    msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 1, "again")
    assert "Pat Doe" not in c.get("/contacts").text
    assert c.get(f"/contacts/{cid}").status_code == 404
    site.post(c, f"/contacts/{cid}/show", {})
    assert "Pat Doe" in c.get("/contacts").text


def test_merge_combines_and_undo_within_30_seconds_only(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    msg(site, u, mb, "inbox", "pat@home.org", "Pat Doe", 7, "Home")
    msg(site, u, mb, "sent", "pat@home.org", "Pat Doe", 6, "Re: Home")
    c.get("/contacts")
    with site.factory() as db:
        a = first_id(db, Contact, email="pat@x.org")
        b = first_id(db, Contact, email="pat@home.org")
    site.post(c, f"/contacts/{b}/edit", {"name": "Pat Doe", "notes": "home notes", "tags": "friend"})
    r = site.post(c, f"/contacts/{a}/merge", {"other_id": str(b)})
    page = c.get(r.headers["location"]).text
    assert "pat@home.org" in page and "home notes" in page and "2 from them, 2 to them" in page
    assert c.get(f"/contacts/{b}").status_code == 404
    assert page.count("Pat Doe") >= 1 and len(c.get("/contacts").text.split("class=\"row\"")) == 2
    with site.factory() as db:
        log = db.scalar(select(ContactMerge))
        assert (log.kept_id, log.merged_id, log.undone) == (a, b, False)
        lid = log.id
    site.post(c, f"/contacts/merges/{lid}/undo", {})
    assert c.get(f"/contacts/{b}").status_code == 200
    page = c.get(f"/contacts/{a}").text
    assert "home notes" not in page and "1 from them, 1 to them" in page
    # a merge older than 30 seconds cannot be undone
    r = site.post(c, f"/contacts/{a}/merge", {"other_id": str(b)})
    with site.factory() as db:
        log = db.scalar(select(ContactMerge).where(ContactMerge.undone.is_(False)))
        log.created_at = utcnow() - timedelta(seconds=31)
        db.commit()
        lid = log.id
    assert site.post(c, f"/contacts/merges/{lid}/undo", {}).status_code == 409
    assert c.get(f"/contacts/{b}").status_code == 404
    with site.factory() as db:
        assert len(db.scalars(select(ContactMerge)).all()) == 2       # the log is kept


def test_no_contact_crosses_accounts(site):
    a = site.login("owner@example.com")
    u, mb = seed(site)
    a.get("/contacts")
    with site.factory() as db:
        cid = db.scalar(select(Contact.id))
        mid = db.scalar(select(Contact.id))
    b = site.login("other@example.com")
    u2, mb2 = make_mailbox(site, email="other@example.com", username="o@example.com")
    msg(site, u2, mb2, "inbox", "zed@z.org", "Zed", 3)
    msg(site, u2, mb2, "sent", "zed@z.org", "Zed", 2)
    page = b.get("/contacts").text
    assert "Zed" in page and "Pat Doe" not in page and "pat@x.org" not in page
    assert b.get(f"/contacts/{cid}").status_code == 404
    assert site.post(b, f"/contacts/{cid}/edit", {"name": "x"}).status_code == 404
    assert site.post(b, f"/contacts/{cid}/hide", {}).status_code == 404
    with site.factory() as db:
        zid = first_id(db, Contact, email="zed@z.org")
    assert site.post(b, f"/contacts/{zid}/merge", {"other_id": str(cid)}).status_code == 404
    assert site.post(b, f"/contacts/{cid}/merge", {"other_id": str(zid)}).status_code == 404
    with site.factory() as db:
        assert getattr(first(db, Contact, id=cid), "name", None) == "Pat Doe"
        s = scope(site, db, "other@example.com")
        assert set(s.contact_ids_by_email()) == {"zed@z.org"}


def test_contacts_in_export_and_deleted_with_everything(site):
    c = site.login("owner@example.com")
    seed(site)
    c.get("/contacts")
    with site.factory() as db:
        cid = db.scalar(select(Contact.id))
    site.post(c, f"/contacts/{cid}/edit", {"name": "Pat Doe", "job_title": "CEO", "notes": "n1", "phone": "+3112"})
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    book = json.loads(z.read("address_book.json"))
    assert book[0]["email"] == "pat@x.org" and book[0]["job_title"] == "CEO"
    assert "TITLE:CEO" in z.read("address_book.vcf").decode()
    assert "pat@x.org" in z.read("address_book.csv").decode()
    site.post(c, "/data/delete", {"confirm": "Delete"})
    with site.factory() as db:
        for model in (Contact, ContactEmail):
            assert db.scalars(select(model)).all() == []


def test_demo_cannot_open_contacts(site):
    c = site.client()
    assert site.post(c, "/demo/start").status_code == 303
    assert c.get("/contacts").status_code == 403


def test_review_fixes_hidden_org_order_of_undo_and_export(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    for e, n in (("ann@acme.com", "Acme"), ("bo@b.org", "Bo Bee"), ("cy@c.org", "Cy Cee")):
        msg(site, u, mb, "inbox", e, n, 9)
        msg(site, u, mb, "sent", e, n, 8)
    c.get("/contacts")
    with site.factory() as db:
        ids = {x.email: x.id for x in db.scalars(select(Contact))}
    org, pat, bo, cy = ids["ann@acme.com"], ids["pat@x.org"], ids["bo@b.org"], ids["cy@c.org"]
    site.post(c, f"/contacts/{org}/edit", {"name": "Acme", "kind": "organisation"})
    site.post(c, f"/contacts/{pat}/edit", {"name": "Pat Doe", "org_name": "Acme", "notes": "secret"})
    site.post(c, f"/contacts/{org}/hide", {})
    assert c.get(f"/contacts/{pat}").status_code == 200                # hidden org: no dead card
    site.post(c, f"/contacts/{org}/show", {})
    # merging the organisation into its member leaves no self-link
    site.post(c, f"/contacts/{pat}/merge", {"other_id": str(org)})
    with site.factory() as db:
        assert db.get(Contact, pat).org_contact_id is None
    # undoing an older merge while a newer one stands is refused
    site.post(c, f"/contacts/{pat}/merge", {"other_id": str(bo)})
    with site.factory() as db:
        first = db.scalars(select(ContactMerge).order_by(ContactMerge.id)).all()[-1].id
    site.post(c, f"/contacts/{pat}/merge", {"other_id": str(cy)})
    assert site.post(c, f"/contacts/merges/{first}/undo", {}).status_code == 409
    # hidden contacts are still in the export
    site.post(c, f"/contacts/{pat}/hide", {})
    book = json.loads(zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content)).read("address_book.json"))
    assert any(b["email"] == "pat@x.org" and b["hidden"] for b in book)


# --- parity 13 Dec: nothing typed is cut or dropped without a word -------------------------------------------

def test_www_links_are_kept_and_other_lines_are_refused_by_name_not_dropped(site):
    c = site.login("owner@example.com")
    seed(site)
    d = c.get("/m/api/contacts").json()
    cid, tok = d["contacts"][0]["id"], site.csrf(c)
    r = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "links": "www.pat.example/work\nhttps://x.org/a"})
    assert r.status_code == 200 and r.json()["contact"]["links"] == ["https://www.pat.example/work", "https://x.org/a"]
    bad = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "links": "pat dot example\nhttps://x.org/a"})
    assert bad.status_code == 422 and "pat dot example" in bad.json()["detail"] and "nothing was saved" in bad.json()["detail"]
    many = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "links": "\n".join("https://x.org/%d" % i for i in range(12))})
    assert many.status_code == 422 and "at most 10" in many.json()["detail"]


def test_too_long_text_is_refused_with_the_field_named_not_cut(site):
    c = site.login("owner@example.com")
    seed(site)
    cid, tok = c.get("/m/api/contacts").json()["contacts"][0]["id"], site.csrf(c)
    r = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "phone": "+31 6 " + "1" * 120})
    assert r.status_code == 422 and "Phone is too long" in r.json()["detail"]
    r = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "notes": "x" * 10001})
    assert r.status_code == 422 and "Notes is too long" in r.json()["detail"]
    ok = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "notes": "y" * 10000})
    assert ok.status_code == 200 and len(ok.json()["contact"]["notes"]) == 10000
    row = [x for x in c.get("/m/api/contacts").json()["contacts"] if x["id"] == cid][0]
    assert len(row["notes"]) == 10000                          # search sees the whole note


def test_a_merge_that_would_cut_phone_numbers_is_refused(site):
    c = site.login("owner@example.com")
    tok = site.csrf(c)
    a = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Ann One", "phone": ", ".join("+31 6 1234 56%02d" % i for i in range(5))}).json()["id"]
    b = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Ann Two", "phone": ", ".join("+31 6 9999 99%02d" % i for i in range(5))}).json()["id"]
    r = c.post(f"/m/api/contacts/{a}/merge", data={"csrf_token": tok, "other_id": str(b)})
    assert r.status_code == 409 and "phone numbers together" in r.json()["detail"]
    assert len(c.get(f"/m/api/contacts/{a}").json()["phone"].split(",")) == 5 and c.get(f"/m/api/contacts/{b}").status_code == 200


def test_address_matching_ignores_plus_tags_and_gmail_dots_like_the_mac():
    from mailroom_web import contacts as cm
    n = cm.normalise_address
    assert n("Guy+crm@X.com") == "guy@x.com"
    assert n("j.smith@gmail.com") == n("jsmith+news@gmail.com") == "jsmith@gmail.com"
    assert n("a.jansen@firm.nl") != n("ajansen@firm.nl")           # dots only fold at Gmail
    assert n("+tag@x.com") == "+tag@x.com" and n("Pat <Pat+x@Y.org>") == "pat@y.org"


def test_a_plus_tagged_or_dotted_sender_is_found_as_the_contact(site):
    u, mb = make_mailbox(site)
    msg(site, u, mb, "inbox", "jan.smith@gmail.com", "Jan Smith", 5, "Quote")
    msg(site, u, mb, "sent", "jan.smith@gmail.com", "Jan Smith", 4, "Re: Quote")
    c = site.login("owner@example.com")
    cid = c.get("/m/api/contacts").json()["contacts"][0]["id"]
    with site.factory() as db:
        ids = scope(site, db).contact_ids_by_email()
    assert ids.get("jansmith+news@gmail.com") == cid and ids.get("JAN.SMITH@gmail.com") == cid
    assert ids.get("other@gmail.com") is None and "jan.smith@gmail.com" in ids
