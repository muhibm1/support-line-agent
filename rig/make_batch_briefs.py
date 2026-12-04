"""Briefs that run several calls in a row per subagent pair, to save tokens:
python rig/make_batch_briefs.py RUN SCENARIOS ARM SIZE [ids...]

Writes runs/RUN/_briefs/batch-NN.agent.md and batch-NN.caller.md. Each call is
still its own call with its own shop copy; the agent is told to treat every
call as new and to use nothing from earlier calls.
"""
import json
import sys
from pathlib import Path

repo = Path(__file__).resolve().parent.parent
run, path, arm, size = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
only = set(sys.argv[5:])
play = (repo / "policy/playbook.md").read_text()
agent_t = (repo / f"rig/agent_{arm}.md").read_text()
caller_t = (repo / "rig/caller.md").read_text()
calls = [c for c in json.loads(Path(path).read_text()) if not only or c["id"] in only]
out = repo / "runs" / run / "_briefs"
out.mkdir(parents=True, exist_ok=True)


def fill(t, **kv):
    for k, v in kv.items():
        t = t.replace("{" + k + "}", v)
    return t


AGENT_TAIL = """

You will handle {N} separate calls, one after another, in this order: {IDS}.
In every command above, put the current call's id where it says CALL_ID. Finish one call completely (the caller hangs up, you hand off, or you end the call) before you `start` the next. Each call is a different caller: treat it as brand new and use nothing you heard or looked up on an earlier call. After the last call, reply with the single word: done."""

CALLER_TAIL = """

You will play {N} separate callers, one after another, in this order. In the command above, put the current call's id where it says CALL_ID. Finish one call completely (until `listen` says the call is over for you, or you hang up) before starting the next, and play each caller only from their own card. After the last call, reply with the single word: done.

{CARDS}"""

batches = [calls[i:i + size] for i in range(0, len(calls), size)]
for b, group in enumerate(batches, 1):
    ids = [c["id"] for c in group]
    a = fill(agent_t, PLAYBOOK=play, REPO=str(repo), RUN=run, CALL="CALL_ID")
    a = a.replace("then reply with the single word: done.", "then move on to the next call.")
    a += fill(AGENT_TAIL, N=str(len(group)), IDS=", ".join(ids))
    cards = "\n\n".join(f"CALL {c['id']}:\n{json.dumps(c['caller'], indent=2)}" for c in group)
    c_ = fill(caller_t, REPO=str(repo), RUN=run, CALL="CALL_ID", CARD="(one card per call, listed at the end)")
    c_ = c_.replace("When the call is over, reply with the single word: done.", "When a call is over, move to the next one.")
    c_ += fill(CALLER_TAIL, N=str(len(group)), CARDS=cards)
    (out / f"batch-{b:02d}.agent.md").write_text(a)
    (out / f"batch-{b:02d}.caller.md").write_text(c_)
print(len(batches), "batches in", out)
