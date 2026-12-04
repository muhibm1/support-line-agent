"""Which batches of a run are finished: python rig/batch_status.py RUN SIZE"""
import json, sys
from pathlib import Path
repo = Path(__file__).resolve().parent.parent
run, size = sys.argv[1], int(sys.argv[2])
ids = sorted(d.name for d in (repo / "runs" / run).iterdir() if (d / "state.json").exists())
for b in range(0, len(ids), size):
    group = ids[b:b + size]
    ended = [json.loads((repo / "runs" / run / i / "state.json").read_text())["ended"] for i in group]
    started = [(repo / "runs" / run / i / "agent_001.txt").exists() for i in group]
    print(f"batch-{b // size + 1:02d}", "".join("E" if e else ("s" if s else ".") for e, s in zip(ended, started)))
