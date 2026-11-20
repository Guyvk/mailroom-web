"""Slice 48: the persona lab's data is made up, complete and stable (the browser run itself is `python -m tests.personas.run`)."""
import re

from .personas.data import PERSONAS, build_mail


def test_ten_personas_with_enough_made_up_mail():
    assert len(PERSONAS) == 10 and len({p["id"] for p in PERSONAS}) == 10
    for p in PERSONAS:
        m = build_mail(p)
        assert 80 <= m["total"] <= 150 and len(m["owed"]) == 3
        assert 2 <= len(p["mailboxes"]) <= 3 and p["goals"] and p["projects"]


def test_everything_is_example_dot_something():
    for p in PERSONAS:
        addrs = [a for _, a in p["mailboxes"]] + [e for _, e, _ in p["people"]]
        for m in build_mail(p)["messages"]:
            addrs += re.findall(r"[\w.+-]+@[\w.-]+", m["sender"] + " " + m["to"])
        assert all(a.endswith(".example") for a in addrs), [a for a in addrs if not a.endswith(".example")][:3]


def test_same_seed_same_mail():
    p = PERSONAS[0]
    assert build_mail(p)["messages"] == build_mail(p)["messages"]


def test_every_pack_a_persona_picks_exists():
    from mailroom_web import packs
    assert {p["pack"] for p in PERSONAS} <= set(packs.load_all())


def test_round1_phone_rules_stay_in_the_stylesheet():
    """Persona round 1: the board must not set a six-column width on a phone (inline style wins without !important),
    and the Digest keeps its search and Fetch button on the phone."""
    css = (__import__("pathlib").Path(__file__).resolve().parent.parent / "mailroom_web/static/m/web.css").read_text()
    assert "grid-template-columns:1fr!important" in css
    assert "body[data-view=today] header .hslot{display:flex" in css


def test_pipeline_page_uses_the_users_own_word(site):
    c = site.login("owner@example.com")
    assert "<p class=\"lede\">Pipeline</p>" in c.get("/m/pipeline").text and "+ New opportunity</button>" in c.get("/m/pipeline").text
    from .test_prefs import save
    save(site, c, w_projects="Deals", w_project="Deal")
    page = c.get("/m/pipeline").text
    assert "<p class=\"lede\">Deals</p>" in page and "+ New deal</button>" in page
