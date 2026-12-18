import cProfile, pstats
from tests.bench_b12_b13 import build
from mailroom_web.models import Message
site, c = build(5000)
with site.factory() as db:
    mid = db.query(Message).filter(Message.direction == "inbox").order_by(Message.date.desc()).first().id
c.get(f"/m/api/messages/{mid}?filed=row")
pr = cProfile.Profile(); pr.enable()
c.get(f"/m/api/messages/{mid}?filed=row")
pr.disable()
pstats.Stats(pr).sort_stats("cumulative").print_stats(60)
