"""Parity fixes B: CRM, Pipeline, card style."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "mailroom_web" / "static" / "m"


def classes(css):
    return set(re.findall(r"\.([a-zA-Z][\w-]*)", css))


def test_new_people_classes_do_not_collide_with_pipeline_cards():
    web, mac, crm = [(ROOT / n).read_text() for n in ("web.css", "mac.css", "crm.js")]
    # the CRM block of web.css must not touch the pipeline card's class names
    block = web.split("New people from", 1)[1].split("More menu in the Mac bar", 1)[0]
    assert not re.search(r"\.(pcard|pname|pmeta|pnote|pdup|pact)\b", block)
    assert ".pcard{" in mac
    for old in ("pcard", "pname", "pmeta", "pnote", "pdup", "pact"):
        assert 'class="%s"' % old not in crm
    assert 'class="npcard"' in crm and ".npcard{" in web


from .test_contacts import seed


def test_crm_status_column_is_filled_and_sorts_by_marks(site):
    c = site.login("owner@example.com")
    seed(site)
    d = c.get("/m/api/contacts").json()
    assert d["contacts"]
    for r in d["contacts"]:
        assert isinstance(r["status"], list) and r["st_rank"] == len(r["status"])
        assert all(s["k"] in ("new", "dup", "merge", "edited") for s in r["status"])
    # contacts made just now carry the Mac's "new" mark
    assert any(s["k"] == "new" for r in d["contacts"] for s in r["status"])
    js = (ROOT / "crm.js").read_text()
    assert "c.st_rank" in js and "Date.parse(c.last)" not in js.split("st: function")[1].split("\n")[0]
    assert "c.status" in js and "new-tag" in js and "dup-tag" in js and "merge-tag" in js
