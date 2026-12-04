import json, sys
for l in open(sys.argv[1] + "/events.jsonl"):
    e = json.loads(l)
    k = e["kind"]
    if k == "agent_say": print("A:", e["text"])
    elif k == "caller_say": print("C:", e["heard"], "[HANGUP]" if e["hangup"] else "")
    elif k == "tool": print("T:", e["name"], e["args"], json.dumps(e["result"])[:160])
