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
