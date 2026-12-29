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


def test_a_turn_is_never_seen_half_written(sim, tmp_path, monkeypatch):
    seen = []
    whole = type(tmp_path).write_text
    def slow(path, text, *rest):
        # What the other side sees at the worst moment: the file is there and still empty.
        path.touch()
        seen.append((tmp_path / "agent_001.txt").exists())
        return whole(path, text, *rest)
    monkeypatch.setattr(type(tmp_path), "write_text", slow)
    sim.write_whole(tmp_path / "agent_001.txt", "Hello")
    assert seen == [False]
    assert (tmp_path / "agent_001.txt").read_text() == "Hello"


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
