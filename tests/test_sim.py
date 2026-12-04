import json
import threading
import time

import pytest


@pytest.fixture()
def sim(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPPORTLINE_RUNS", str(tmp_path))
    import importlib
    import supportline.sim as s
    importlib.reload(s)
    s.WAIT_SECONDS = 5
    return s


SC = {"id": "t1", "caller_phone": "+17135551128", "faults": {"timeout_after_apply": ["4817"]},
      "caller": {"who": "Ana"}, "expect": {"secret": True}}


def test_turns_and_tools(sim):
    d = sim.prepare("r", SC, "plain")
    assert "expect" not in json.loads((d / "scenario.json").read_text())
    def caller():
        assert sim.caller_listen(d).startswith("AGENT: Hello")
        sim.caller_reply(d, "cancel 4817 please", False)
        assert "Done" in sim.caller_listen(d)
        sim.caller_reply(d, "thanks bye", True)
    t = threading.Thread(target=caller)
    t.start()
    assert sim.agent_say(d, "Hello, automated assistant here") == "CALLER: cancel 4817 please"
    r = json.loads(sim.plain_tool(d, "cancel_order", ["4817"]))
    assert r["error"] == "timeout"
    r = json.loads(sim.plain_tool(d, "cancel_order", ["4817"]))
    assert r["ok"] is False and "already cancelled" in r["error"]
    out = sim.agent_say(d, "Done")
    assert "hung up" in out
    t.join()
    kinds = [json.loads(l)["kind"] for l in (d / "events.jsonl").read_text().splitlines()]
    assert kinds.count("tool") == 2 and kinds.count("caller_say") == 2
