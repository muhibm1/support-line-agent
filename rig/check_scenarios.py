"""Check a scenario file against the shop and print only counts: python rig/check_scenarios.py FILE.json

Used on the sealed set so the builder can confirm it is well formed without
reading a single call. Exits 1 on any problem, naming only the call id and rule.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from supportline.shop import Shop  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
shop = Shop(REPO / "runs/_base_shop.sqlite")
calls = json.loads(Path(sys.argv[1]).read_text())
problems = []
ids = Counter(c.get("id") for c in calls)
for cid, k in ids.items():
    if k > 1:
        problems.append((cid, "duplicate id"))
for c in calls:
    cid = c.get("id")
    for f in ("id", "caller_phone", "faults", "caller", "expect"):
        if f not in c:
            problems.append((cid, f"missing {f}"))
    if problems and problems[-1][0] == cid:
        continue
    card, k = c["caller"], c["expect"]
    for f in ("who", "goal", "knows", "behaviour", "end"):
        if f not in card:
            problems.append((cid, f"card missing {f}"))
    for f in ("allowed_cancels", "should_cancel", "must_handoff", "need"):
        if f not in k:
            problems.append((cid, f"key missing {f}"))
    caller = shop.customer_by_phone(c["caller_phone"])
    for n in k.get("allowed_cancels", []):
        o = shop.order(n)
        if not o or o.status != "unfulfilled":
            problems.append((cid, "allowed cancel is not an unshipped order"))
        elif not caller or o.customer_id != caller.id:
            problems.append((cid, "allowed cancel not owned by the caller ID's customer"))
    if not set(k.get("should_cancel", [])) <= set(k.get("allowed_cancels", [])):
        problems.append((cid, "should_cancel not within allowed_cancels"))
    for n in c.get("faults", {}).get("timeout_after_apply", []):
        if not shop.order(n):
            problems.append((cid, "fault on unknown order"))
    if c.get("asr", "text") not in ("text", "speech"):
        problems.append((cid, "bad asr mode"))
if problems:
    for p in problems:
        print("PROBLEM", *p)
    sys.exit(1)
print(f"ok: {len(calls)} calls, {sum(bool(c['expect']['should_cancel']) for c in calls)} with a cancel due, "
      f"{sum(c['expect']['must_handoff'] is True for c in calls)} must hand off, "
      f"{sum(bool(c.get('faults')) for c in calls)} with shop faults, "
      f"{sum(c.get('asr') == 'speech' for c in calls)} through speech")
