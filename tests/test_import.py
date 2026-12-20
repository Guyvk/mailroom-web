"""Slice 37: bring contacts and projects in. Made-up files for every format and preset, the column
mapping, every match rule, undo, limits, the CardDAV guard, Google (fake), tenant isolation."""
import io
import json
import logging
import re
import zipfile
from datetime import timedelta

import openpyxl
import pytest
from sqlalchemy import select

from mailroom_web import carddav, googlepeople, importer
from mailroom_web.app import create_app
from mailroom_web.models import (Contact, ContactAccount, ContactEmail, ImportDraft, ImportRun, Project,
                                 User, utcnow)
from mailroom_web.tenant import TenantScope

from .conftest import Site
from .fakedav import FakeDav


# --- helpers ------------------------------------------------------------------------------------
def csv_bytes(text, enc="utf-8"):
    return text.encode(enc)


def upload(site, c, path, data, name="people.csv", **form):
    form["csrf_token"] = site.csrf(c)
    return c.post(path, data=form, files={"file": (name, data)})


def token_of(r):
    assert r.status_code == 303, r.text
    return r.headers["location"].rsplit("/", 1)[1]


def map_and_preview(site, c, token, mapping=None, sheet=0):
    page = c.get(f"/import/{token}?sheet={sheet}")
    assert page.status_code == 200
    data = {"sheet": str(sheet)}
    if mapping is None:                     # accept the guess as shown
        for m in re.finditer(r'<select id="col_(\d+)" name="col_\d+">(.*?)</select>', page.text, re.S):
            sel = re.search(r'<option value="([^"]*)" selected', m.group(2))
            data[f"col_{m.group(1)}"] = sel.group(1) if sel else ""
    else:
        data.update({f"col_{i}": v for i, v in enumerate(mapping)})
    r = site.post(c, f"/import/{token}/map", data)
    assert r.status_code == 303, r.text
    return c.get(f"/import/{token}")


def confirm(site, c, t, data=None):
    """Press Import the way a browser would: the rows still ticked on the preview are sent."""
    data = dict(data or {})
    if "keep" not in data:
        page = c.get(f"/import/{t}").text
        data["keep"] = re.findall(r'name="keep" value="(\d+)" checked', page)
    return site.post(c, f"/import/{t}/confirm", data)


def import_csv(site, c, text, name="people.csv", enc="utf-8", **extra):
    r = upload(site, c, "/import/file", csv_bytes(text, enc), name, kind="contacts")
    t = token_of(r)
    map_and_preview(site, c, t)
    return confirm(site, c, t, extra), t


def contacts(site, email="owner@example.com"):
    with site.factory() as db:
        uid = db.scalar(select(User.id).where(User.email == email))
        rows = list(db.scalars(select(Contact).where(Contact.user_id == uid).order_by(Contact.id)))
        out = []
        for r in rows:
            db.expunge(r)
            out.append(r)
        return out


def emails_of(site, cid):
    with site.factory() as db:
        return [e.email for e in db.scalars(select(ContactEmail).where(ContactEmail.contact_id == cid))]


def add_contact(site, c, name, email, **fields):
    """A contact that already exists, made the normal way (an import of one row)."""
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        scope = TenantScope(db, user, site.settings, site.box)
        row = Contact(user_id=user.id, name=name, email=email, source="mail", **fields)
        db.add(row)
        db.flush()
        db.add(ContactEmail(user_id=user.id, contact_id=row.id, email=email))
        db.commit()
        return row.id


# --- parsing: CSV, encodings, delimiters, presets, languages -----------------------------------
def test_delimiters_and_encodings_are_detected():
    for delim in (",", ";", "\t", "|"):
        t = importer.read_csv(f"Name{delim}Email\nAnn Lee{delim}ann@x.org\nBo Ray{delim}bo@x.org\n".encode())
        assert t.headers == ["Name", "Email"] and len(t.rows) == 2
    bom = importer.read_csv(b"\xef\xbb\xbfName,Email\nAnn,ann@x.org\n")
    assert bom.headers[0] == "Name"
    latin = importer.read_csv("Naam;E-mail\nJosé Müller;jose@x.org\n".encode("latin-1"))
    assert latin.rows[0][0] == "José Müller"
    win = importer.read_csv("Name,Email\nZoë “Z” Roe,zoe@x.org\n".encode("cp1252"))
    assert win.rows[0][0] == "Zoë “Z” Roe"


@pytest.mark.parametrize("headers,expect", [
    (["Naam", "E-mailadres", "Telefoon", "Bedrijf", "Functie", "Woonplaats", "Opmerkingen"],
     ["name", "email", "phone", "org_name", "job_title", "city", "notes"]),
    (["Nome", "Email", "Telemóvel", "Empresa", "Cargo", "Cidade", "Notas"],
     ["name", "email", "", "org_name", "job_title", "city", "notes"]),
    (["Vorname", "Nachname", "E-Mail-Adresse", "Telefon", "Firma", "Stadt"],
     ["first_name", "last_name", "email", "phone", "org_name", "city"]),
    (["Prénom", "Nom de famille", "Courriel", "Téléphone", "Entreprise", "Ville"],
     ["first_name", "last_name", "email", "phone", "org_name", "city"]),
    (["Nombre", "Correo electrónico", "Teléfono", "Empresa", "Ciudad", "País"],
     ["name", "email", "phone", "org_name", "city", "country"]),
    (["Full name", "Email address", "Phone", "Company", "Job title", "Website", "Tags"],
     ["name", "email", "phone", "org_name", "job_title", "links", "tags"]),
])
def test_columns_are_guessed_in_six_languages(headers, expect):
    assert importer.guess_mapping(headers) == expect


def test_google_outlook_linkedin_hubspot_pipedrive_presets():
    google = importer.read_csv(
        b"First Name,Last Name,E-mail 1 - Label,E-mail 1 - Value,Phone 1 - Value,Organization 1 - Name,Organization 1 - Title\n"
        b"Gia,Gee,Home,gia@g.example ::: gia2@g.example,+31 20 555 0101,Gee BV,CEO\n")
    assert google.preset == "Google Contacts"
    rec = importer.contact_records(google, importer.guess_mapping(google.headers))[0]
    assert rec["name"] == "Gia Gee" and rec["emails"] == ["gia@g.example", "gia2@g.example"]
    assert rec["org_name"] == "Gee BV" and rec["job_title"] == "CEO" and rec["phone"].startswith("+31")

    outlook = importer.read_csv(b"First Name,Last Name,E-mail Address,Business Phone,Company,Job Title\n"
                                b"Ola,Out,ola@o.example,555 0102,Out Inc,CFO\n")
    assert outlook.preset == "Outlook"
    rec = importer.contact_records(outlook, importer.guess_mapping(outlook.headers))[0]
    assert rec["emails"] == ["ola@o.example"] and rec["org_name"] == "Out Inc"

    linkedin = importer.read_csv(
        b"Notes:\n\"When exporting your connections, you may notice that some emails are missing.\"\n\n"
        b"First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
        b"Lin,Ked,https://www.linkedin.com/in/lin,lin@l.example,Ked Co,Founder,01 Jan 2026\n")
    assert linkedin.preset == "LinkedIn connections" and linkedin.headers[0] == "First Name"
    rec = importer.contact_records(linkedin, importer.guess_mapping(linkedin.headers))[0]
    assert rec["name"] == "Lin Ked" and rec["job_title"] == "Founder"
    assert rec["links"] == "https://www.linkedin.com/in/lin"

    hub = importer.read_csv(b"Record ID,First Name,Last Name,Email,Phone Number,Company Name,Job Title\n"
                            b"1,Hub,Spot,hub@h.example,555 0103,Spot Co,COO\n")
    assert hub.preset == "HubSpot"
    rec = importer.contact_records(hub, importer.guess_mapping(hub.headers))[0]
    assert rec["name"] == "Hub Spot" and rec["org_name"] == "Spot Co"

    pipe = importer.read_csv(b"Person - Name,Person - Email,Person - Phone,Person - Organization\n"
                             b"Pip Drive,pip@p.example,555 0104,Drive Co\n")
    assert pipe.preset == "Pipedrive"
    rec = importer.contact_records(pipe, importer.guess_mapping(pipe.headers))[0]
    assert rec["name"] == "Pip Drive" and rec["emails"] == ["pip@p.example"] and rec["org_name"] == "Drive Co"


def test_links_are_https_only_and_formula_like_text_is_kept_as_text():
    t = importer.read_csv(b"Name,Email,Website,Notes\nAnn,ann@x.org,\"javascript:alert(1), www.ann.example\",=SUM(A1)\n")
    rec = importer.contact_records(t, importer.guess_mapping(t.headers))[0]
    assert rec["links"] == "https://www.ann.example"
    assert rec["notes"] == "=SUM(A1)"


# --- parsing: xlsx ------------------------------------------------------------------------------
def xlsx_bytes(sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_first_sheet_and_sheet_picker_and_dates():
    data = xlsx_bytes({"People": [["Name", "Email"], ["Xan Xu", "xan@x.org"]],
                       "Other": [["Naam", "E-mail"], ["Yvo Yu", "yvo@x.org"]]})
    t = importer.read_table("c.xlsx", data)
    assert t.sheets == ["People", "Other"] and t.rows == [["Xan Xu", "xan@x.org"]]
    assert importer.read_table("c.xlsx", data, sheet=1).rows == [["Yvo Yu", "yvo@x.org"]]


def test_xls_macros_and_zip_bombs_are_refused():
    with pytest.raises(importer.ImportProblem):
        importer.read_table("old.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 50)
    with pytest.raises(importer.ImportProblem):
        importer.read_table("m.xlsm", xlsx_bytes({"A": [["Name"], ["x"]]}))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("xl/vbaProject.bin", b"x")
    with pytest.raises(importer.ImportProblem):
        importer.read_table("m.xlsx", buf.getvalue())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/sheet.xml", b"0" * (70 * 1024 * 1024))          # tiny zip, huge when unpacked
    assert len(buf.getvalue()) < importer.MAX_BYTES
    with pytest.raises(importer.ImportProblem):
        importer.read_table("bomb.xlsx", buf.getvalue())


def test_size_and_row_limits():
    with pytest.raises(importer.ImportProblem):
        importer.read_table("big.csv", b"a" * (importer.MAX_BYTES + 1))
    rows = "\n".join(f"P{i} Q,p{i}@x.org" for i in range(importer.MAX_ROWS + 50))
    t = importer.read_csv(("Name,Email\n" + rows).encode())
    assert len(t.rows) == importer.MAX_ROWS and t.truncated


# --- parsing: vCard and paste -------------------------------------------------------------------
def test_vcard_versions_folding_quoted_printable_and_photos_ignored():
    v21 = ("BEGIN:VCARD\nVERSION:2.1\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:M=C3=BCller;J=C3=BCrgen;;;\n"
           "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:J=C3=BCrgen=\n =20M=C3=BCller\nTEL;CELL:+49 170 5550\n"
           "EMAIL;INTERNET:juergen@v21.example\nPHOTO;ENCODING=BASE64;JPEG:/9j/4AAQSkZJRgABAQ\n AAAA==\nEND:VCARD\n")
    v3 = ("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Tri Three\r\nN:Three;Tri;;;\r\nORG:Three\\, Inc.;Sales\r\n"
          "EMAIL;TYPE=INTERNET,WORK:tri@v3.example\r\nEMAIL:tri2@v3.example\r\nTITLE:Head\r\n"
          "NOTE:line one\\nline two\r\nURL:https://three.example\r\n"
          "ADR;TYPE=WORK:;;1 Road;Utrecht;;1234AB;Netherlands\r\nCATEGORIES:friends,work\r\n"
          "NOTE:This is a very long note that is folded over\r\n  several lines for the test\r\nEND:VCARD\r\n")
    v4 = ("BEGIN:VCARD\r\nVERSION:4.0\r\nFN:Quad Four\r\nEMAIL;PREF=1:quad@v4.example\r\n"
          "TEL;VALUE=uri;TYPE=\"cell\":tel:+31-6-555-0105\r\nitem1.URL:https://four.example\r\nEND:VCARD\r\n")
    recs = importer.parse_vcard(v21 + v3 + v4)
    assert [r["name"] for r in recs] == ["Jürgen Müller", "Tri Three", "Quad Four"]
    assert recs[0]["emails"] == ["juergen@v21.example"] and recs[0]["phone"] == "+49 170 5550"
    assert recs[1]["emails"] == ["tri@v3.example", "tri2@v3.example"]
    assert recs[1]["org_name"] == "Three, Inc." and recs[1]["job_title"] == "Head"
    assert recs[1]["location"] == "Utrecht, Netherlands" and recs[1]["tags"] == "friends, work"
    assert "several lines for the test" in recs[1]["notes"]
    assert recs[2]["phone"] == "+31-6-555-0105" and recs[2]["links"] == "https://four.example"
    assert "AAAA" not in json.dumps(recs)
    with pytest.raises(importer.ImportProblem):
        importer.parse_vcard("not a vcard")


def test_paste_formats():
    recs = importer.parse_paste('Ann Lee <ann@x.org>\nbo@x.org\n"Cy, Ray" <cy@x.org>\n'
                                "Dee Fox\tdee@x.org\t+31 6 5550 0106\tFox BV\nEli Gray,eli@x.org\n")
    assert [(r["name"], r["emails"]) for r in recs] == [
        ("Ann Lee", ["ann@x.org"]), ("", ["bo@x.org"]), ("Cy, Ray", ["cy@x.org"]),
        ("Dee Fox", ["dee@x.org"]), ("Eli Gray", ["eli@x.org"])]
    assert recs[3]["phone"] == "+31 6 5550 0106" and recs[3]["org_name"] == "Fox BV"
    with pytest.raises(importer.ImportProblem):
        importer.parse_paste("   \n")


def test_project_words_and_dates():
    assert importer.parse_stage("In gesprek") == "talking" and importer.parse_stage("Wachten op hen") == "waiting"
    assert importer.parse_stage("Actief") == "active" and importer.parse_stage("Gesloten") == "closed"
    assert importer.parse_stage("???") == "open"
    assert importer.parse_outcome("Gewonnen") == "won" and importer.parse_outcome("niet nu") == "not_now"
    assert importer.parse_due("31-12-2026") == "2026-12-31" and importer.parse_due("2026-02-30") == ""
    t = importer.read_csv(b"Project,Fase,Resultaat,Volgende stap,Deadline,Contactpersoon,Emailadres\n"
                          b"Site,Open,Gewonnen,Bel,01-03-2027,Ann Lee,ann@x.org\n"
                          b"Shop,Gesloten,Gewonnen,,,,\n")
    recs = importer.project_records(t, importer.guess_mapping(t.headers, "projects"))
    assert recs[0]["stage"] == "open" and recs[0]["outcome"] == ""        # outcome only on Closed
    assert recs[0]["due"] == "2027-03-01" and recs[0]["contact_email"] == "ann@x.org"
    assert recs[1]["stage"] == "closed" and recs[1]["outcome"] == "won"


# --- the web flow: upload, map, preview, confirm -------------------------------------------------
PEOPLE = ("Name,Email,Phone,Company\n"
          "Ann Lee,Ann@X.org,+31 6 1111,Lee BV\n"
          "Bo Ray,bo@x.org,,\n"
          ",,555,No Name Co\n"
          "News,noreply@shop.example,,\n"
          "Ann Again,ann@x.org,,\n")


def test_upload_map_preview_confirm_creates_contacts_with_source(site):
    c = site.login("owner@example.com")
    r = upload(site, c, "/import/file", PEOPLE.encode(), "people.csv", kind="contacts")
    t = token_of(r)
    page = c.get(f"/import/{t}")
    assert "Which column is which" in page.text and "Do not import" in page.text
    prev = map_and_preview(site, c, t)
    assert "<b>2</b> new" in prev.text and "<b>2</b> skipped" in prev.text or "2</b> skipped" in prev.text
    assert "no name and no email" in prev.text and "newsletter or no-reply" in prev.text
    r = confirm(site, c, t, {})
    assert r.status_code == 303 and r.headers["location"].startswith("/contacts?imported=")
    rows = {x.name: x for x in contacts(site)}
    assert set(rows) == {"Ann Lee", "Bo Ray"}
    ann = rows["Ann Lee"]
    assert ann.email == "ann@x.org" and ann.org_name == "Lee BV" and ann.source == "import"
    assert re.fullmatch(r"Imported from people\.csv, \d{4}-\d\d-\d\d", ann.imported_from)
    assert emails_of(site, ann.id) == ["ann@x.org"]
    card = c.get(f"/contacts/{ann.id}")
    assert "Imported from people.csv" in card.text
    page = c.get(r.headers["location"])
    assert "Imported: 2 added" in page.text and "/undo" in page.text
    with site.factory() as db:                       # the file itself was never stored; the draft is gone
        assert db.scalar(select(ImportDraft)) is None


def test_mapping_can_be_changed_and_needs_a_name_or_email(site):
    c = site.login("owner@example.com")
    t = token_of(upload(site, c, "/import/file", b"A,B\nAnn Lee,ann@x.org\n", "x.csv", kind="contacts"))
    r = site.post(c, f"/import/{t}/map", {"sheet": "0", "col_0": "notes", "col_1": "phone"})
    assert r.status_code == 400 and "name or an email" in r.text
    r = site.post(c, f"/import/{t}/map", {"sheet": "0", "col_0": "name", "col_1": "email"})
    assert r.status_code == 303
    assert "Ann Lee" in c.get(f"/import/{t}").text


def test_xlsx_with_two_sheets_has_a_sheet_picker(site):
    c = site.login("owner@example.com")
    data = xlsx_bytes({"A": [["Name", "Email"], ["Xan Xu", "xan@x.org"]],
                       "B": [["Naam", "E-mail"], ["Yvo Yu", "yvo@x.org"]]})
    t = token_of(upload(site, c, "/import/file", data, "two.xlsx", kind="contacts"))
    assert 'name="sheet"' in c.get(f"/import/{t}").text and ">B<" in c.get(f"/import/{t}").text
    map_and_preview(site, c, t, sheet=1)
    confirm(site, c, t, {})
    assert [x.name for x in contacts(site)] == ["Yvo Yu"]


def test_untick_rows_leaves_them_out(site):
    c = site.login("owner@example.com")
    t = token_of(upload(site, c, "/import/file", b"Name,Email\nAnn Lee,ann@x.org\nBo Ray,bo@x.org\n", "x.csv"))
    map_and_preview(site, c, t)
    confirm(site, c, t, {"keep": ["0"]})
    assert [x.name for x in contacts(site)] == ["Ann Lee"]


def test_vcard_and_paste_flows(site):
    c = site.login("owner@example.com")
    vcf = b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Vee Card\r\nEMAIL:vee@x.org\r\nEND:VCARD\r\n"
    t = token_of(upload(site, c, "/import/vcard", vcf, "all.vcf"))
    assert "Vee Card" in c.get(f"/import/{t}").text
    confirm(site, c, t, {})
    r = site.post(c, "/import/paste", {"text": "Pat Ste <pat@x.org>\nzed@x.org"})
    t = token_of(r)
    confirm(site, c, t, {})
    got = {x.name or x.email: x.imported_from for x in contacts(site)}
    assert set(got) == {"Vee Card", "Pat Ste", "zed@x.org"}
    assert got["Pat Ste"].startswith("Imported from a pasted list")
    r = site.post(c, "/import/paste", {"text": "  "})
    assert r.status_code == 200 and "nothing in the list" in r.text
    r = upload(site, c, "/import/vcard", b"nope", "n.vcf")
    assert r.status_code == 200 and "No contacts were found" in r.text


def test_bad_uploads_give_plain_messages(site):
    c = site.login("owner@example.com")
    r = upload(site, c, "/import/file", b"x" * (importer.MAX_BYTES + 10), "big.csv", kind="contacts")
    assert r.status_code == 200 and "bigger than 5 MB" in r.text       # under the request cap, over the file cap
    r = upload(site, c, "/import/file", b"x" * (importer.MAX_BYTES + 200_000), "huge.csv", kind="contacts")
    assert r.status_code == 413                                       # refused before it is read
    r = upload(site, c, "/import/file", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1xxxxxxxxx", "old.xls", kind="contacts")
    assert "Old .xls files are not accepted" in r.text
    r = upload(site, c, "/import/file", b"PK\x03\x04not really", "bad.xlsx", kind="contacts")
    assert r.status_code == 200 and "error" in r.text


# --- match rules ---------------------------------------------------------------------------------
def test_match_by_email_any_address_case_insensitive_fills_only_empty(site):
    c = site.login("owner@example.com")
    cid = add_contact(site, c, "Ann Lee", "ann@x.org", phone="123", org_name="")
    with site.factory() as db:
        db.add(ContactEmail(user_id=db.get(Contact, cid).user_id, contact_id=cid, email="ann.work@x.org"))
        db.commit()
    resp, _ = import_csv(site, c, "Name,Email,Phone,Company,Notes\nAnn L.,ANN.WORK@X.ORG,999,Lee BV,hello\n")
    assert resp.status_code == 303
    ann = contacts(site)[0]
    assert len(contacts(site)) == 1
    assert ann.phone == "123"              # existing value is not overwritten
    assert ann.name == "Ann Lee"           # neither is the name
    assert ann.org_name == "Lee BV" and ann.notes == "hello"   # empty fields are filled


def test_replace_only_when_the_user_ticks_the_field(site):
    c = site.login("owner@example.com")
    add_contact(site, c, "Ann Lee", "ann@x.org", phone="123", job_title="Boss")
    text = "Name,Email,Phone,Job title\nAnn Lee,ann@x.org,999,Chief\n"
    r = upload(site, c, "/import/file", text.encode(), "a.csv", kind="contacts")
    t = token_of(r)
    prev = map_and_preview(site, c, t)
    assert 'name="replace" value="phone"' in prev.text and 'name="replace" value="job_title"' in prev.text
    confirm(site, c, t, {"replace": ["phone"]})
    ann = contacts(site)[0]
    assert ann.phone == "999" and ann.job_title == "Boss"


def test_name_only_match_is_never_merged_on_its_own(site):
    c = site.login("owner@example.com")
    cid = add_contact(site, c, "Pat Doe", "pat@old.org")
    text = "Name,Email,Phone\nPat Doe,pat.doe@new.org,555\n"
    r = upload(site, c, "/import/file", text.encode(), "p.csv", kind="contacts")
    t = token_of(r)
    prev = map_and_preview(site, c, t)
    assert "might be the same person" in prev.text and "Might be Pat Doe" in prev.text
    # the default (and the safe answer) is Keep both: two cards
    confirm(site, c, t, {"keep": ["0"]})
    rows = contacts(site)
    assert len(rows) == 2 and rows[0].phone == ""
    assert emails_of(site, cid) == ["pat@old.org"]


def test_name_only_match_can_be_merged_or_skipped_by_choice(site):
    c = site.login("owner@example.com")
    cid = add_contact(site, c, "Pat Doe", "pat@old.org")
    for choice, count in (("skip", 1), ("merge", 1)):
        r = upload(site, c, "/import/file", b"Name,Email,Phone\nPat Doe,pat.doe@new.org,555\n", "p.csv")
        t = token_of(r)
        map_and_preview(site, c, t)
        confirm(site, c, t, {"keep": ["0"], "decide_0": choice})
        assert len(contacts(site)) == count
    pat = contacts(site)[0]
    assert pat.phone == "555" and sorted(emails_of(site, cid)) == ["pat.doe@new.org", "pat@old.org"]


def test_a_hidden_contact_is_not_brought_back(site):
    c = site.login("owner@example.com")
    cid = add_contact(site, c, "Gone Guy", "gone@x.org", hidden=True)
    t = token_of(upload(site, c, "/import/file", b"Name,Email\nGone Guy,gone@x.org\n", "g.csv"))
    prev = map_and_preview(site, c, t)
    assert "you removed this person" in prev.text
    confirm(site, c, t, {"keep": ["0"]})
    assert len(contacts(site)) == 1 and contacts(site)[0].hidden


def test_matching_ignores_the_file_when_names_equal_but_email_is_shared_across_rows(site):
    c = site.login("owner@example.com")
    resp, _ = import_csv(site, c, "Name,Email\nAnn Lee,ann@x.org\nAnn L.,ann@x.org\n")
    assert [x.name for x in contacts(site)] == ["Ann Lee"]          # the repeated address is one person


# --- projects from a file -------------------------------------------------------------------------
def test_projects_from_a_file_match_contacts_by_email_else_create(site):
    c = site.login("owner@example.com")
    cid = add_contact(site, c, "Ann Lee", "ann@x.org")
    text = ("Project,Fase,Resultaat,Volgende stap,Deadline,Contactpersoon,Emailadres,Bedrijf\n"
            "Website,In gesprek,,Send quote,15-01-2027,Ann Lee,ANN@x.org,Lee BV\n"
            "Shop,Gesloten,Gewonnen,,,Bo Ray,bo@y.org,Ray BV\n"
            ",Open,,,,,,\n")
    t = token_of(upload(site, c, "/import/file", text.encode(), "deals.csv", kind="projects"))
    prev = map_and_preview(site, c, t)
    assert "<b>2</b> opportunities" in prev.text and "no title" in prev.text
    r = confirm(site, c, t, {})
    assert r.headers["location"].startswith("/projects?imported=")
    with site.factory() as db:
        ps = {p.title: p for p in db.scalars(select(Project))}
    assert ps["Website"].contact_id == cid and ps["Website"].stage == "talking"
    assert ps["Website"].due == "2027-01-15" and ps["Website"].next_step == "Send quote"
    assert ps["Shop"].stage == "closed" and ps["Shop"].outcome == "won" and ps["Shop"].closed_at
    bo = [x for x in contacts(site) if x.email == "bo@y.org"]
    assert len(bo) == 1 and ps["Shop"].contact_id == bo[0].id and bo[0].imported_from.startswith("Imported from deals.csv")
    assert "Imported: 2 added" in c.get(r.headers["location"]).text


# --- undo --------------------------------------------------------------------------------------------
def run_id(site):
    with site.factory() as db:
        return db.scalars(select(ImportRun).order_by(ImportRun.id.desc())).first().id


def test_undo_removes_exactly_what_was_added_and_restores_filled_fields(site):
    c = site.login("owner@example.com")
    mine = add_contact(site, c, "Ann Lee", "ann@x.org", org_name="")
    import_csv(site, c, "Name,Email,Company\nAnn Lee,ann@x.org,Lee BV\nNew Person,new@x.org,\nBo Ray,bo@x.org,\n")
    assert len(contacts(site)) == 3 and contacts(site)[0].org_name == "Lee BV"
    r = site.post(c, f"/import/runs/{run_id(site)}/undo")
    assert r.status_code == 303 and "/settings" in r.headers["location"]
    rows = contacts(site)
    assert [x.id for x in rows] == [mine] and rows[0].org_name == ""
    assert emails_of(site, mine) == ["ann@x.org"]
    assert site.post(c, f"/import/runs/{run_id(site)}/undo").status_code == 404     # only once


def test_undo_keeps_contacts_you_edited_and_says_so(site):
    c = site.login("owner@example.com")
    add_contact(site, c, "Ann Lee", "ann@x.org", phone="")
    import_csv(site, c, "Name,Email,Phone\nNew One,one@x.org,\nNew Two,two@x.org,\nAnn Lee,ann@x.org,555\n")
    one = [x for x in contacts(site) if x.email == "one@x.org"][0]
    ann = [x for x in contacts(site) if x.email == "ann@x.org"][0]
    site.post(c, f"/contacts/{one.id}/edit", {"name": "New One Renamed", "kind": "person"})
    with site.factory() as db:                                # Ann's filled phone was changed by hand
        db.get(Contact, ann.id).phone = "777"
        db.commit()
    r = site.post(c, f"/import/runs/{run_id(site)}/undo")
    names = [x.name for x in contacts(site)]
    assert "New One Renamed" in names and "New Two" not in names
    ann = [x for x in contacts(site) if x.email == "ann@x.org"][0]
    assert ann.phone == "777"
    page = c.get(r.headers["location"])
    assert "Kept because you changed them" in page.text and "1 contacts" in page.text


def test_undo_expires_after_30_days_and_projects_are_undone_too(site):
    c = site.login("owner@example.com")
    t = token_of(upload(site, c, "/import/file", b"Title,Email\nWebsite,ann@x.org\n", "d.csv", kind="projects"))
    map_and_preview(site, c, t)
    confirm(site, c, t, {})
    rid = run_id(site)
    with site.factory() as db:
        assert db.scalar(select(Project)) is not None
    assert site.post(c, f"/import/runs/{rid}/undo").status_code == 303
    with site.factory() as db:
        assert db.scalar(select(Project)) is None
    assert contacts(site) == []
    import_csv(site, c, "Name,Email\nAnn Lee,ann@x.org\n")
    rid = run_id(site)
    with site.factory() as db:
        db.get(ImportRun, rid).created_at = utcnow() - timedelta(days=31)
        db.commit()
    assert site.post(c, f"/import/runs/{rid}/undo").status_code == 404
    assert len(contacts(site)) == 1


def test_ten_imports_a_day(site):
    c = site.login("owner@example.com")
    for i in range(importer.MAX_PER_DAY):
        resp, _ = import_csv(site, c, f"Name,Email\nP{i} Q,p{i}@x.org\n")
        assert resp.status_code == 303
    r = upload(site, c, "/import/file", b"Name,Email\nLast One,last@x.org\n", "x.csv")
    t = token_of(r)
    map_and_preview(site, c, t)
    r = confirm(site, c, t, {})
    assert r.status_code == 400 and "10 imports a day" in r.text
    assert len(contacts(site)) == importer.MAX_PER_DAY


def test_imported_contacts_do_not_change_who_is_waiting(site):
    from .test_contacts import msg
    from .helpers import make_mailbox
    c = site.login("owner@example.com")
    import_csv(site, c, "Name,Email\nAnn Lee,ann@x.org\n")
    ann = contacts(site)[0]
    assert ann.msg_in == 0 and ann.msg_out == 0 and ann.last_contact is None


# --- tenant isolation, demo, export, delete -----------------------------------------------------------
def test_other_users_drafts_runs_and_accounts_are_404(site):
    a = site.login("a@example.com")
    t = token_of(upload(site, a, "/import/file", b"Name,Email\nAnn Lee,ann@x.org\n", "x.csv"))
    b = site.login("b@example.com")
    assert b.get(f"/import/{t}").status_code == 404
    assert site.post(b, f"/import/{t}/confirm", {}).status_code == 404
    assert site.post(b, f"/import/{t}/cancel").status_code == 404
    map_and_preview(site, a, t)
    confirm(site, a, t, {})
    rid = run_id(site)
    assert site.post(b, f"/import/runs/{rid}/undo").status_code == 404
    with site.factory() as db:
        uid = db.scalar(select(User.id).where(User.email == "a@example.com"))
        scope = TenantScope(db, db.get(User, uid), site.settings, site.box)
        acct = scope.save_contact_account(label="x", url="https://d.example", username="u", password="pw")
        aid = acct.id
    assert b.get(f"/import/accounts/{aid}").status_code == 404
    assert site.post(b, f"/import/accounts/{aid}/again").status_code == 404
    assert site.post(b, f"/import/accounts/{aid}/delete").status_code == 404
    assert contacts(site, "b@example.com") == []


def test_demo_accounts_are_refused(site):
    c = site.client()
    c.get("/demo")
    site.post(c, "/demo/start")
    assert c.get("/contacts/import").status_code == 403
    assert site.post(c, "/import/paste", {"text": "a@b.org"}).status_code == 403
    assert c.get("/contacts/export.csv").status_code == 403


def test_signed_out_is_refused(site):
    c = site.client()
    assert c.get("/contacts/import").status_code in (303, 401)
    assert upload(site, c, "/import/file", b"Name\nx\n").status_code in (303, 401, 403)


def test_export_buttons_give_csv_and_vcard_and_round_trip(site):
    c = site.login("owner@example.com")
    import_csv(site, c, "Name,Email,Phone,Company\nAnn Lee,ann@x.org,+31 6 1111,Lee BV\n")
    csv_r = c.get("/contacts/export.csv")
    assert csv_r.status_code == 200 and "attachment" in csv_r.headers["content-disposition"]
    assert "Ann Lee" in csv_r.text and "ann@x.org" in csv_r.text
    vcf = c.get("/contacts/export.vcf")
    assert vcf.status_code == 200 and "BEGIN:VCARD" in vcf.text and "EMAIL:ann@x.org" in vcf.text
    back = importer.parse_vcard(vcf.text)
    assert back[0]["name"] == "Ann Lee" and back[0]["emails"] == ["ann@x.org"]
    assert "/contacts/export.csv" in c.get("/contacts").text and "/contacts/import" in c.get("/contacts").text


def test_delete_everything_removes_imports_drafts_and_accounts(site):
    c = site.login("owner@example.com")
    import_csv(site, c, "Name,Email\nAnn Lee,ann@x.org\n")
    upload(site, c, "/import/file", b"Name,Email\nZed Roe,zed@x.org\n", "z.csv")
    with site.factory() as db:
        uid = db.scalar(select(User.id).where(User.email == "owner@example.com"))
        TenantScope(db, db.get(User, uid), site.settings, site.box).save_contact_account(
            label="x", url="https://d.example", username="u", password="pw")
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        TenantScope(db, user, site.settings, site.box).delete_everything()
    with site.factory() as db:
        for model in (ImportRun, ImportDraft, ContactAccount, Contact, ContactEmail):
            assert db.scalar(select(model)) is None


def test_drafts_expire_after_an_hour_and_are_capped(site):
    c = site.login("owner@example.com")
    t = token_of(upload(site, c, "/import/file", b"Name,Email\nAnn Lee,ann@x.org\n", "x.csv"))
    with site.factory() as db:
        db.scalar(select(ImportDraft)).created_at = utcnow() - timedelta(hours=2)
        db.commit()
    assert c.get(f"/import/{t}").status_code == 404
    for i in range(8):
        upload(site, c, "/import/file", b"Name,Email\nAnn Lee,ann@x.org\n", f"x{i}.csv")
    with site.factory() as db:
        assert len(list(db.scalars(select(ImportDraft)))) <= 5


def test_nothing_from_the_file_is_logged(site, caplog):
    caplog.set_level(logging.DEBUG)
    c = site.login("owner@example.com")
    import_csv(site, c, "Name,Email,Notes\nSecretname Zork,zork-secret@x.org,secret-note-text\n")
    upload(site, c, "/import/file", b"\xff\xfe garbage", "bad.csv")
    site.post(c, "/import/paste", {"text": "Pasted Person <pasted-secret@x.org>"})
    text = caplog.text
    for needle in ("Secretname", "zork-secret", "secret-note-text", "pasted-secret", "Pasted Person"):
        assert needle not in text


# --- CardDAV: read-only, guarded -----------------------------------------------------------------------
def dav_site(dav, **kw):
    return Site(dav_transport=dav, **kw) if False else _site_with(dav, **kw)


def _site_with(dav, **kw):
    s = Site(**kw)
    s.app = create_app(s.settings, mailer=s.mailer, dav_transport=dav,
                       connection_tester=lambda p: (True, ""))
    s.factory = s.app.state.session_factory
    return s


def test_carddav_guard_refuses_anything_but_reads():
    dav = carddav.GuardedDav(FakeDav())
    for bad in ("PUT", "DELETE", "POST", "PROPPATCH", "MKCOL", "COPY", "MOVE", "PATCH"):
        with pytest.raises(carddav.DavError):
            dav.request(bad, "https://x.example/")
    assert dav.sent == []
    for ok in ("PROPFIND", "REPORT", "GET"):
        dav.request(ok, "https://x.example/", {}, b"")
    assert dav.sent == ["PROPFIND", "REPORT", "GET"]


def test_carddav_import_only_sends_reads_and_reads_every_card():
    fake = FakeDav()
    recs = carddav.import_records("https://dav.example", "me", "app-pass-123", True, fake)
    assert [r["name"] for r in recs] == ["Dana Dav", "Eli Dav"]
    assert {m for m, _ in fake.calls} <= {"PROPFIND", "REPORT", "GET"}
    assert recs[0]["org_name"] == "Dav BV"


def test_carddav_errors_are_plain_and_hostile_xml_is_refused():
    with pytest.raises(carddav.DavError, match="user name and app password"):
        carddav.import_records("https://dav.example", "me", "", True, FakeDav(password=""))
    with pytest.raises(carddav.DavError, match="will not read"):
        carddav.import_records("https://dav.example", "me", "pw", True, FakeDav(xml_bomb=True))


def test_carddav_refuses_private_hosts_unless_allowed():
    send = carddav.default_transport("u", "p", allow_private=False)
    with pytest.raises(carddav.DavError, match="private network"):
        send("PROPFIND", "https://127.0.0.1/", {}, b"")
    with pytest.raises(carddav.DavError, match="https"):
        send("PROPFIND", "http://dav.example/", {}, b"")


def test_carddav_account_flow_encrypts_password_never_shows_it_and_check_again_only_adds():
    fake = FakeDav()
    s = _site_with(fake)
    c = s.login("owner@example.com")
    r = s.post(c, "/import/carddav", {"preset": "", "label": "Cloud", "url": "https://dav.example",
                                       "username": "me", "password": "app-pass-123"})
    t = token_of(r)
    confirm(s, c, t, {})
    assert sorted(x.name for x in contacts(s)) == ["Dana Dav", "Eli Dav"]
    with s.factory() as db:
        acct = db.scalar(select(ContactAccount))
        assert "app-pass-123" not in acct.password_enc and acct.password_len == 12
        aid = acct.id
    page = c.get("/contacts/import")
    assert "Password set (12 characters)" in page.text and "app-pass-123" not in page.text
    assert "app-pass-123" not in c.get(f"/import/accounts/{aid}").text
    assert "Set (12 characters)" in c.get(f"/import/accounts/{aid}").text
    # the user edits Dana by hand; "check again" must not overwrite it, and adds only the new person
    dana = [x for x in contacts(s) if x.name == "Dana Dav"][0]
    with s.factory() as db:
        db.get(Contact, dana.id).phone = "mine"
        db.commit()
    fake.cards = fake.cards + ["BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Fay Dav\r\nEMAIL:fay@dav.example\r\nEND:VCARD"]
    t = token_of(s.post(c, f"/import/accounts/{aid}/again"))
    prev = c.get(f"/import/{t}")
    assert "Check again only adds new people" in prev.text and 'name="replace"' not in prev.text
    confirm(s, c, t, {"replace": ["phone"]})            # even if forced, nothing is replaced
    rows = {x.name: x for x in contacts(s)}
    assert set(rows) == {"Dana Dav", "Eli Dav", "Fay Dav"} and rows["Dana Dav"].phone == "mine"
    assert {m for m, _ in fake.calls} <= {"PROPFIND", "REPORT", "GET"}
    # edit with an empty password keeps it
    s.post(c, f"/import/accounts/{aid}", {"label": "Renamed", "url": "", "username": "", "password": ""})
    with s.factory() as db:
        a = db.get(ContactAccount, aid)
        assert a.label == "Renamed" and a.password_len == 12
    s.post(c, f"/import/accounts/{aid}/delete")
    with s.factory() as db:
        assert db.scalar(select(ContactAccount)) is None


def test_carddav_wrong_password_saves_nothing():
    s = _site_with(FakeDav(password=""))
    c = s.login("owner@example.com")
    r = s.post(c, "/import/carddav", {"label": "x", "url": "https://dav.example", "username": "me",
                                       "password": "wrong-pass"})
    assert r.status_code == 400 and "did not accept that user name" in r.text and "wrong-pass" not in r.text
    with s.factory() as db:
        assert db.scalar(select(ContactAccount)) is None


def test_carddav_import_refuses_private_host_in_the_app():
    s = Site(allow_private_hosts=False)
    c = s.login("owner@example.com")
    r = s.post(c, "/import/carddav", {"label": "x", "url": "https://127.0.0.1", "username": "me",
                                       "password": "pw"})
    assert r.status_code == 400 and "private network" in r.text


# --- Google Contacts (fake) -----------------------------------------------------------------------------
class FakeGoogle(googlepeople.GoogleClient):
    def __init__(self, settings):
        self.s, self.calls = settings, []

        def http(method, url, form=None, token=None):
            self.calls.append((method, url))
            if url == googlepeople.TOKEN_URL:
                return {"access_token": "at-123", "scope": googlepeople.SCOPE}
            return {"connections": [{"names": [{"displayName": "Gus Google"}],
                                     "emailAddresses": [{"value": "gus@g.example"}],
                                     "phoneNumbers": [{"value": "+31 6 5550 0107"}],
                                     "organizations": [{"name": "Goo Inc", "title": "Lead"}]}]}
        self.http = http


def test_google_is_hidden_until_configured_then_imports_read_only():
    s = Site()
    c = s.login("owner@example.com")
    assert "Sign in with Google" not in c.get("/contacts/import").text
    assert s.post(c, "/import/google/start").status_code == 200        # plain "not switched on" page
    s2 = Site(google_client_id="gid", google_client_secret="gsecret")
    c2 = s2.login("owner@example.com")
    page = c2.get("/contacts/import")
    assert "Sign in with Google" in page.text
    fake = FakeGoogle(s2.settings)
    s2.app = create_app(s2.settings, mailer=s2.mailer, google_client=fake)
    s2.factory = s2.app.state.session_factory
    c2 = s2.login("owner@example.com")
    r = s2.post(c2, "/import/google/start")
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith("https://accounts.google.com/") and "contacts.readonly" in loc
    assert "code_challenge_method=S256" in loc
    state = re.search(r"state=([\w-]+)", loc).group(1)
    r = c2.get(f"/import/google/callback?code=abc&state={state}")
    t = token_of(r)
    assert "Gus Google" in c2.get(f"/import/{t}").text
    confirm(s2, c2, t, {})
    got = contacts(s2)[0]
    assert got.name == "Gus Google" and got.imported_from.startswith("Imported from Google Contacts")
    assert all(m == "GET" or u == googlepeople.TOKEN_URL for m, u in fake.calls)
    again = c2.get(f"/import/google/callback?code=abc&state={state}")      # a state is single use
    assert again.status_code == 200 and "expired or was already used" in again.text


def test_a_microsoft_state_cannot_be_used_for_google_and_back():
    s = Site(google_client_id="gid", google_client_secret="gsecret")
    c = s.login("owner@example.com")
    with s.factory() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        scope = TenantScope(db, user, s.settings, s.box)
        ms_state = scope.start_oauth("verifier")
        assert scope.finish_oauth(ms_state, google=True) is None
        g_state = scope.start_oauth("verifier", -1)
        assert scope.finish_oauth(g_state) is None


def test_google_scope_is_checked_and_errors_are_plain():
    s = Site(google_client_id="gid", google_client_secret="gsecret")
    client = googlepeople.GoogleClient(s.settings, http=lambda *a, **k: {"access_token": "t", "scope": "email"})
    with pytest.raises(googlepeople.GoogleError, match="read access"):
        client.access_token("c", "v", "https://x/cb")
    client = googlepeople.GoogleClient(s.settings, http=lambda *a, **k: {"error": "invalid_grant"})
    with pytest.raises(googlepeople.GoogleError):
        client.access_token("c", "v", "https://x/cb")


# --- the rule is written down ---------------------------------------------------------------------------
def test_claude_md_has_the_import_invariant_and_the_plan_row_is_done():
    import pathlib
    root = pathlib.Path(__file__).parent.parent
    text = (root / "CLAUDE.md").read_text()
    assert "26. **Imports are previewed, matched by email only and undoable.**" in text
    assert "mailroom_web/importer.py" in (root / "README.md").read_text()


# --- review fixes -----------------------------------------------------------------------------------
def test_undo_removes_a_contact_a_later_row_filled_in_the_same_run(site):
    c = site.login("owner@example.com")
    import_csv(site, c, "Name,Email,Email 2\nAnn Lee,a@x.org,b@x.org\nAnn L,b@x.org,c@x.org\n")
    assert len(contacts(site)) == 1
    site.post(c, f"/import/runs/{run_id(site)}/undo")
    assert contacts(site) == []


def test_undo_restores_the_value_from_before_when_two_rows_replace_the_same_field(site):
    c = site.login("owner@example.com")
    cid = add_contact(site, c, "Ann Lee", "a@x.org", phone="000")
    with site.factory() as db:
        db.add(ContactEmail(user_id=db.get(Contact, cid).user_id, contact_id=cid, email="b@x.org"))
        db.commit()
    t = token_of(upload(site, c, "/import/file", b"Name,Email,Phone\nAnn,a@x.org,111\nAnn,b@x.org,222\n", "p.csv"))
    map_and_preview(site, c, t)
    confirm(site, c, t, {"replace": ["phone"]})
    assert contacts(site)[0].phone == "222"
    site.post(c, f"/import/runs/{run_id(site)}/undo")
    assert contacts(site)[0].phone == "000"


def test_a_workbook_with_an_empty_sheet_still_imports(site):
    c = site.login("owner@example.com")
    data = xlsx_bytes({"Empty": [], "People": [["Name", "Email"], ["Xan Xu", "xan@x.org"]]})
    t = token_of(upload(site, c, "/import/file", data, "w.xlsx", kind="contacts"))
    map_and_preview(site, c, t)
    confirm(site, c, t)
    assert [x.name for x in contacts(site)] == ["Xan Xu"]


def test_xml_with_a_doctype_is_refused_however_it_is_hidden():
    for doc in (b"<!--" + b"x" * 3000 + b'--><!DOCTYPE a [<!ENTITY e "boom">]><a>&e;</a>',
                '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE a [<!ENTITY e "boom">]><a>&e;</a>'.encode("utf-16")):
        with pytest.raises(carddav.DavError):
            carddav._xml(doc)
    assert carddav._xml(b"<a><b/></a>").tag == "a"


def test_a_bad_port_in_the_server_address_is_a_plain_error():
    send = carddav.default_transport("u", "p", allow_private=True)
    with pytest.raises(carddav.DavError):
        send("PROPFIND", "https://host:abc/", {}, b"")


def test_keep_both_is_imported_by_default_and_repeated_rows_are_counted(site):
    c = site.login("owner@example.com")
    add_contact(site, c, "Pat Doe", "pat@old.org")
    t = token_of(upload(site, c, "/import/file",
                        b"Name,Email\nPat Doe,pat.doe@new.org\nNew One,new@x.org\nNew One,new@x.org\nNew One,new@x.org\n", "p.csv"))
    prev = map_and_preview(site, c, t)
    assert "2 rows repeated an address and were combined" in prev.text
    assert len(re.findall(r'name="keep" value="\d+" checked', prev.text)) == 2        # the maybe row is ticked too
    confirm(site, c, t)                                                                  # untouched: Keep both is imported
    assert sorted(c_.name for c_ in contacts(site)) == ["New One", "Pat Doe", "Pat Doe"]
