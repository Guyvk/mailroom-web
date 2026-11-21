"""Parity fixes B: CRM, Pipeline, card style."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "mailroom_web" / "static" / "m"


def classes(css):
    return set(re.findall(r"\.([a-zA-Z][\w-]*)", css))


def test_new_people_classes_do_not_collide_with_pipeline_cards():
    web, mac, crm = [(ROOT / n).read_text() for n in ("web.css", "mac.css", "crm.js")]
    # the CRM block of web.css must not touch the pipeline card's class names
    assert not re.search(r"\.(pcard|pname|pmeta|pnote|pdup|pact)\b", web)
    assert ".pcard{" in mac
    for old in ("pcard", "pname", "pmeta", "pnote", "pdup", "pact"):
        assert 'class="%s"' % old not in crm
    assert 'class="npcard"' in crm and ".npcard{" in web
