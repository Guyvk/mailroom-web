"""Slice 29: the generated sales site says what is true now and never uploads the holding page."""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def pages():
    return [p for p in SITE.rglob("*.html") if "backup-coming-soon" not in p.parts]


def test_the_site_is_built_from_build_py_and_is_up_to_date(tmp_path):
    before = {p: p.read_bytes() for p in SITE.rglob("*") if p.is_file()}
    subprocess.run([sys.executable, str(ROOT / "docs/site/build.py")], check=True, capture_output=True)
    after = {p: p.read_bytes() for p in SITE.rglob("*") if p.is_file()}
    assert before == after, "run python3 docs/site/build.py and commit the result"


def test_demo_links_go_to_the_live_demo_and_the_opens_at_launch_note_is_gone():
    home = (SITE / "index.html").read_text()
    assert "https://app.mailroom.studio/demo" in home
    for p in pages():
        text = p.read_text()
        assert "Demo opens at launch" not in text, p
        assert "demo opens at launch" not in text.lower(), p


def test_payment_and_hosting_wording():
    text = "\n".join(p.read_text() for p in pages())
    assert "Stripe" in text and "merchant of record" in text
    assert "lemon" not in text.lower() and "paddle" not in text.lower()
    assert "hosted in switzerland (infomaniak), a country with an eu adequacy decision" in text.lower()
    assert "servers in the EU" not in text and "EU hosting" not in text
    assert "being set up" in text                                    # Microsoft sign-in is not live yet


def test_app_legal_pages_use_the_same_hosting_wording(site=None):
    for name in ("privacy", "subprocessors"):
        t = (ROOT / "mailroom_web/templates/legal" / f"{name}.html").read_text()
        assert "Switzerland (Infomaniak)" in t and "EU adequacy decision" in t
        assert "servers in the EU" not in t and "(EU)" not in t


def test_the_upload_list_leaves_out_the_holding_page():
    listed = (ROOT / "docs/site/upload-list.txt").read_text().split()
    assert "index.html" in listed and "join.php" in listed
    assert not any(f.startswith("backup-coming-soon") for f in listed)


def test_home_carries_mail_contacts_and_projects_and_claims_only_what_is_built():
    home = (SITE / "index.html").read_text()
    assert "Get through your mail easier, manage your contacts better, and track new project opportunities" in home
    for section in ('id="mail"', 'id="contacts"', 'id="projects"'):
        assert section in home
    assert "Log in" in home and "/login" in home                        # the Log in link stays
    low = home.lower()
    for not_built in ("import your contacts from", "team sharing is", "invoicing is included", "sync with google"):
        assert not_built not in low
    assert "being set up" in low                                        # Microsoft sign-in is still not live


def test_the_simple_crm_guide_exists_is_in_nav_sitemap_upload_list_and_editor():
    page = SITE / "simple-crm-for-freelancers" / "index.html"
    assert page.exists() and "A simple CRM for freelancers" in page.read_text()
    assert "/simple-crm-for-freelancers/" in (SITE / "sitemap.xml").read_text()
    assert "simple-crm-for-freelancers/index.html" in (ROOT / "docs/site/upload-list.txt").read_text().split()
    assert "simple-crm-for-freelancers" in (SITE / "edit/lib.php").read_text()
    home = (SITE / "index.html").read_text()
    assert "/simple-crm-for-freelancers/" in home and "Log in" in page.read_text()


def test_pages_no_longer_say_it_is_not_a_crm_or_tracks_no_contacts():
    text = "\n".join(p.read_text() for p in pages()).lower()
    assert "does not track deals or contacts" not in text
    assert "or manage contacts" not in text
