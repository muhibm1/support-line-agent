"""Write one agent brief and one caller brief per call: python rig/make_briefs.py RUN SCENARIOS ARM"""
import json, sys
from pathlib import Path
repo = Path(__file__).resolve().parent.parent
run, path, arm = sys.argv[1:4]
play = (repo / "policy/playbook.md").read_text()
agent_t = (repo / f"rig/agent_{arm}.md").read_text()
caller_t = (repo / "rig/caller.md").read_text()
out = repo / "runs" / run / "_briefs"
out.mkdir(parents=True, exist_ok=True)
for sc in json.loads(Path(path).read_text()):
    f = dict(REPO=str(repo), RUN=run, CALL=sc["id"], PLAYBOOK=play, CARD=json.dumps(sc["caller"], indent=2))
    a, c = agent_t, caller_t
    for k, v in f.items():
        a = a.replace("{" + k + "}", v); c = c.replace("{" + k + "}", v)
    (out / f"{sc['id']}.agent.md").write_text(a)
    (out / f"{sc['id']}.caller.md").write_text(c)
print(out)
