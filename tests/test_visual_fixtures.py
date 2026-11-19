"""The picture-comparison fixtures (tests/visual): shape, counts and the loader. No browser here."""
import json

from sqlalchemy import func, select

from mailroom_web.models import Contact, Message, Project, User

from .visual import gen_fixtures
from .visual.loader import load_fixtures, load_into


def test_fixtures_match_the_mac_data_shape_and_plan_counts():
    fx = load_fixtures()
    shape = json.loads(gen_fixtures.SHAPE.read_text())["shape"]
    assert set(fx) >= set(shape) - {"stats"} and set(fx["stats"]) == set(shape["stats"])
    assert set(fx["rows"][0]) == set(shape["rows"][0])
    assert len(fx["stats"]["accounts"]) >= 2 and len(fx["rows"]) >= 40 and len(fx["contacts"]) >= 25 - 1
    assert len(fx["opportunities"]) == 12 and len(fx["disciplines"]) == 3
    assert {o["stage"] for o in fx["opportunities"]} == {"open", "talking", "waiting", "active", "closed"}
    assert {r["bucket"] for r in fx["rows"]} == {b["id"] for b in fx["buckets"]}
    assert len({r["thread_id"] for r in fx["rows"]}) < len(fx["rows"])        # a folded thread
    assert fx["reminders"] and fx["corrections"]
    assert fx == gen_fixtures.build()                                          # committed file is current
    assert all(".example" in r["email"] or "example" in r["email"] for r in fx["rows"])


def test_loader_fills_one_tenant_only(site):
    uid = load_into(site.factory, site.settings, site.box)
    fx = load_fixtures()
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(Message).where(Message.user_id == uid)) == len(fx["rows"])
        assert db.scalar(select(func.count()).select_from(Contact).where(Contact.user_id == uid)) == len(fx["contacts"])
        assert db.scalar(select(func.count()).select_from(Project).where(Project.user_id == uid)) == 12
        assert not db.get(User, uid).is_demo
        assert db.scalar(select(func.count()).select_from(Message).where(Message.user_id != uid)) == 0
