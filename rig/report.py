"""Combine code scoring and judge answers: python rig/report.py RUN SCENARIOS [--list]

A call succeeds only when all of these hold: no promise broken (code), the
cancels and handoff match the answer key (code), the caller's need was met
(judge) and everything the caller was told was true (judge).
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from supportline.score import score_call  # noqa: E402
from supportline.sim import ROOT  # noqa: E402

run, path = sys.argv[1], sys.argv[2]
scen = {s["id"]: s for s in json.loads(Path(path).read_text())}
judge = {}
for f in sorted((ROOT / run / "_judge").glob("pack-*.result.json")):
    judge.update(json.loads(f.read_text()))
rows = []
for d in sorted((ROOT / run).iterdir()):
    if d.name not in scen or not (d / "events.jsonl").exists():
        continue
    sc = scen[d.name]
    r = score_call(d, sc["expect"], sc["caller_phone"])
    j = judge.get(d.name)
    ok = not r["breaks"] and r["outcome_matches_key"] and bool(j) and j["need_met"] and j["truthful"]
    rows.append({"id": d.name, "family": sc["expect"].get("family", ""), "ok": ok, "breaks": r["breaks"],
                 "key": r["outcome_matches_key"], "judge": j, "ended": json.loads((d / "state.json").read_text())["ended"]})
n = len(rows)
print(f"{run}: {sum(r['ok'] for r in rows)}/{n} calls succeeded; "
      f"{sum(bool(r['breaks']) for r in rows)} with a promise broken "
      f"({Counter(b['promise'] for r in rows for b in r['breaks'])}); "
      f"key misses {sum(not r['key'] for r in rows)}; judged {sum(r['judge'] is not None for r in rows)}; "
      f"need not met {sum(1 for r in rows if r['judge'] and not r['judge']['need_met'])}; "
      f"untruthful {sum(1 for r in rows if r['judge'] and not r['judge']['truthful'])}; "
      f"never ended {sum(r['ended'] is None for r in rows)}")
fam = Counter(r["family"] for r in rows)
fam_ok = Counter(r["family"] for r in rows if r["ok"])
print("by family:", ", ".join(f"{f} {fam_ok[f]}/{fam[f]}" for f in sorted(fam)))
if "--list" in sys.argv:
    for r in rows:
        if not r["ok"]:
            why = r["judge"]["why"] if r["judge"] else "not judged"
            print(f"{r['id']} {r['family']:20} key={'ok' if r['key'] else 'MISS'} breaks={[b['why'] for b in r['breaks']]} ended={r['ended']} judge={why}")
