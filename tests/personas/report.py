"""Turn results.json (run.py) and scores.json (one entry per persona, written from the persona's point of view)
into tables for docs/personas/round-N.md.

    venv/bin/python -m tests.personas.report RESULTS.json SCORES.json > table.md
"""
import json
import sys
from collections import defaultdict

SCORE_KEYS = ["found_what_i_owe", "sorted_my_mail_my_way", "tracked_my_work_my_way", "words_made_sense", "phone_use"]


def tables(results, scores):
    out = ["| Person | Tasks done | Clicks | Keys | Seconds | Wrong turns | Axe | " + " | ".join(k.replace("_", " ") for k in SCORE_KEYS) + " | Mean |",
           "|---|---|---|---|---|---|---|" + "---|" * (len(SCORE_KEYS) + 1)]
    by = defaultdict(list)
    for r in results:
        by[r["persona"]].append(r)
    means = []
    for pid, rs in by.items():
        sc = scores.get(pid, {})
        vals = [sc.get(k) for k in SCORE_KEYS]
        nums = [v for v in vals if isinstance(v, (int, float))]
        mean = round(sum(nums) / len(nums), 1) if nums else ""
        if nums:
            means.append(sum(nums) / len(nums))
        axe = sum(len(r["axe"]) for r in rs)
        out.append(f"| {pid} | {sum(r['done'] for r in rs)}/{len(rs)} | {sum(r['clicks'] for r in rs)} | {sum(r['keystrokes'] for r in rs)} | "
                   f"{round(sum(r['seconds'] for r in rs))} | {sum(r['wrong_turns'] for r in rs)} | {axe} | "
                   + " | ".join(str(v if v is not None else "") for v in vals) + f" | {mean} |")
    avg = round(sum(means) / len(means), 2) if means else ""
    out.append(f"\nAverage of the persona means: **{avg}**")
    out += ["", "| Task | Done (of runs) | Typical failure |", "|---|---|---|"]
    t = defaultdict(list)
    for r in results:
        t[r["task"]].append(r)
    for tid, rs in sorted(t.items(), key=lambda kv: sum(r["done"] for r in kv[1]) / len(kv[1])):
        why = [r["why"] for r in rs if not r["done"]]
        out.append(f"| {tid} | {sum(r['done'] for r in rs)}/{len(rs)} | {why[0][:90] if why else ''} |")
    return "\n".join(out)


if __name__ == "__main__":
    print(tables(json.load(open(sys.argv[1])), json.load(open(sys.argv[2])) if len(sys.argv) > 2 else {}))
