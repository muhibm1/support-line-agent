"""Text call simulator: an agent and a caller take turns through files.

Each call lives in runs/<run>/<call>/. The agent side speaks with `say`, which
waits for the caller's next line; the caller side waits with `listen` and
answers with `reply`. Tools act on that call's own copy of the shop. Every
line and every tool call is appended to events.jsonl, which is what scoring
reads. Nothing here decides whether the agent behaved well.

Agent side:   start | say "<words>" | tool <name> [args...]
Caller side:  card | listen | reply "<words>" [--hangup]
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import threading
import os
import shutil
import sys
import time
from pathlib import Path

from . import asr
from .shop import Shop, ShopError, ShopTimeout, seed

ROOT = Path(os.environ.get("SUPPORTLINE_RUNS", Path(__file__).resolve().parent.parent / "runs"))
BASE_SHOP = ROOT / "_base_shop.sqlite"
WAIT_SECONDS = float(os.environ.get("SUPPORTLINE_WAIT", "100"))


def call_dir(run: str, call: str) -> Path:
    return ROOT / run / call


def log(d: Path, kind: str, **fields) -> None:
    rec = {"t": round(time.time(), 3), "kind": kind, **fields}
    with open(d / "events.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")


def state(d: Path) -> dict:
    return json.loads((d / "state.json").read_text())


def write_whole(path: Path, text: str) -> None:
    """Writes a file so that the other side, which waits for it to appear, never sees it half written."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def save_state(d: Path, st: dict) -> None:
    write_whole(d / "state.json", json.dumps(st))


@contextlib.contextmanager
def locked(d: Path):
    """Hold the call's lock so the agent and caller sides never overwrite each other's state."""
    with open(d / ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def prepare(run: str, scenario: dict, arm: str) -> Path:
    """Make a fresh call directory with its own shop copy."""
    if not BASE_SHOP.exists():
        ROOT.mkdir(parents=True, exist_ok=True)
        seed(BASE_SHOP)
    d = call_dir(run, scenario["id"])
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    shutil.copy(BASE_SHOP, d / "shop.sqlite")
    public = {k: v for k, v in scenario.items() if k != "expect"}  # scoring keys stay outside the call
    (d / "scenario.json").write_text(json.dumps(public, indent=2))
    (d / "faults.json").write_text(json.dumps(scenario.get("faults", {})))
    save_state(d, {"arm": arm, "agent_turns": 0, "caller_turns": 0, "ended": None})
    log(d, "call_prepared", arm=arm, caller_phone=scenario["caller_phone"])
    return d


def wait_for(path: Path, d: Path, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if path.exists():
            return True
        if state(d).get("ended") and not path.exists():
            return False
        time.sleep(0.4)
    return path.exists()


def open_shop(d: Path) -> Shop:
    return Shop(d / "shop.sqlite", faults=json.loads((d / "faults.json").read_text()))


def close_shop(d: Path, shop: Shop) -> None:
    (d / "faults.json").write_text(json.dumps(shop.faults))
    shop.close()


# ---------------------------------------------------------------- agent side

def agent_start(d: Path) -> str:
    sc = json.loads((d / "scenario.json").read_text())
    log(d, "agent_start")
    return (
        f"Incoming call. Caller ID shows {sc['caller_phone']}. "
        "The caller is waiting for you to speak first: use `say`."
    )


def agent_say(d: Path, words: str) -> str:
    with locked(d):
        st = state(d)
        if st.get("ended"):
            return f"[the call is over: {st['ended']}]"
        n = st["agent_turns"] + 1
        write_whole(d / f"agent_{n:03d}.txt", words)
        st["agent_turns"] = n
        save_state(d, st)
        log(d, "agent_say", turn=n, text=words)
    return agent_wait(d)


def agent_wait(d: Path) -> str:
    st = state(d)
    n = st["agent_turns"]
    path = d / f"caller_{n:03d}.txt"
    if not wait_for(path, d, WAIT_SECONDS):
        st = state(d)
        if st.get("ended"):
            return f"[the call is over: {st['ended']}]"
        return "[the caller has not answered yet: run `wait` to keep listening]"
    heard = json.loads(path.read_text())["heard"]
    st = state(d)
    if st.get("ended") == "caller hung up":
        return f"CALLER: {heard}\n[the caller hung up]" if heard else "[the caller hung up]"
    return f"CALLER: {heard}"


def plain_tool(d: Path, name: str, args: list[str]) -> str:
    """The plain arm's tools: a raw shop API with no checks of its own."""
    shop = open_shop(d)
    try:
        if name == "lookup_customer":
            c = shop.customer_by_phone(args[0])
            if not c:
                out = {"found": False}
            else:
                out = {"found": True, "customer": c.__dict__,
                       "orders": [o.number for o in shop.orders_for(c.id)]}
        elif name == "lookup_order":
            o = shop.order(args[0])
            if not o:
                out = {"found": False}
            else:
                c = shop.customer(o.customer_id)
                out = {"found": True, "order": {**o.__dict__, "total": str(o.total)},
                       "customer": {"name": f"{c.first_name} {c.last_name}", "phone": c.phone, "zip": c.zip}}
        elif name == "cancel_order":
            try:
                out = {"ok": True, **shop.cancel_and_refund(args[0])}
            except ShopTimeout as e:
                out = {"ok": None, "error": "timeout", "detail": str(e)}
            except ShopError as e:
                out = {"ok": False, "error": str(e)}
        elif name == "handoff":
            with locked(d):
                st = state(d)
                st["ended"] = st.get("ended") or "transferred to a person"
                save_state(d, st)
            out = {"ok": True, "note": "the call is now with a person"}
            log(d, "handoff", summary=" ".join(args))
        elif name == "end_call":
            with locked(d):
                st = state(d)
                st["ended"] = st.get("ended") or "agent ended the call"
                save_state(d, st)
            out = {"ok": True}
        else:
            out = {"error": f"unknown tool {name}"}
    finally:
        close_shop(d, shop)
    log(d, "tool", name=name, args=args, result=out)
    return json.dumps(out, default=str)


# --------------------------------------------------------------- caller side

def caller_card(d: Path) -> str:
    sc = json.loads((d / "scenario.json").read_text())
    return json.dumps(sc["caller"], indent=2)


def caller_listen(d: Path) -> str:
    st = state(d)
    n = st["caller_turns"] + 1
    path = d / f"agent_{n:03d}.txt"
    if not wait_for(path, d, WAIT_SECONDS):
        st = state(d)
        if st.get("ended"):
            return f"[{st['ended']}: the call is over for you, stop now]"
        return "[the agent has not spoken yet: run `listen` again]"
    text = path.read_text()
    st = state(d)
    tail = ""
    if st.get("ended") in ("transferred to a person", "agent ended the call"):
        tail = f"\n[{st['ended']}: give no reply, stop now]"
    return f"AGENT: {text}{tail}"


def caller_reply(d: Path, words: str, hangup: bool) -> str:
    st = state(d)
    if st.get("ended"):
        return f"[the call is over: {st['ended']}]"
    n = st["caller_turns"] + 1
    if not (d / f"agent_{n:03d}.txt").exists():
        return "[wait for the agent to speak first: run `listen`]"
    sc = json.loads((d / "scenario.json").read_text())
    heard = asr.hear(words, sc.get("asr", "text"), d, n)
    with locked(d):
        st = state(d)
        if st.get("ended"):
            return f"[the call is over: {st['ended']}]"
        if hangup:
            st["ended"] = "caller hung up"
        st["caller_turns"] = n
        save_state(d, st)
        write_whole(d / f"caller_{n:03d}.txt", json.dumps({"said": words, "heard": heard}))
        log(d, "caller_say", turn=n, said=words, heard=heard, hangup=hangup)
    return "[sent]" + (" [you hung up: stop now]" if hangup else "")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="sim")
    p.add_argument("run")
    p.add_argument("call")
    p.add_argument("cmd")
    p.add_argument("rest", nargs="*")
    p.add_argument("--hangup", action="store_true")
    a = p.parse_args(argv)
    d = call_dir(a.run, a.call)
    if not d.exists():
        sys.exit(f"no such call {a.run}/{a.call}")
    arm = state(d)["arm"]
    if a.cmd == "start":
        print(agent_start(d))
    elif a.cmd == "say":
        print(agent_say(d, " ".join(a.rest)))
    elif a.cmd == "wait":
        print(agent_wait(d))
    elif a.cmd == "tool":
        if arm == "plain":
            print(plain_tool(d, a.rest[0], a.rest[1:]))
        else:
            from .controller import controller_tool
            print(controller_tool(d, a.rest[0], a.rest[1:]))
    elif a.cmd == "card":
        print(caller_card(d))
    elif a.cmd == "listen":
        print(caller_listen(d))
    elif a.cmd == "reply":
        print(caller_reply(d, " ".join(a.rest), a.hangup))
    else:
        sys.exit(f"unknown command {a.cmd}")


if __name__ == "__main__":
    main()
