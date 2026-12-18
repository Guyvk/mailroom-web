import cProfile, pstats
from tests.bench_b12_b13 import build
site, c = build(5000)
c.get("/m/api/digest")
pr = cProfile.Profile(); pr.enable()
c.get("/m/api/digest")
pr.disable()
pstats.Stats(pr).sort_stats("tottime").print_stats(18)
