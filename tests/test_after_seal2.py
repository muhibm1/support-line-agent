"""Fixes made after the second sealed test of 2026-12-04. They do not change that score."""

from supportline.controller import clear_yes
from tests.test_controller import Call, owners_with_unfulfilled, spoken, world  # noqa: F401


def test_someone_elses_instruction_is_not_a_clear_yes():
    assert not clear_yes("My partner told me to cancel it")
    assert not clear_yes("my wife said cancel it")
    assert not clear_yes("he wants it cancelled, yes")
    assert clear_yes("Yes, cancel it")
    assert clear_yes("yeah go ahead")


def test_relayed_yes_does_not_cancel(world):
    _, _, base = world
    c, o = owners_with_unfulfilled(base)[0]
    call = Call(world, c.phone, idx=6001, answers=["My partner told me to cancel it", "My partner said so"])
    call.caller(f"order {spoken(o.number)}, zip {spoken(c.zip)}")
    call.tool("verify", spoken(o.number), spoken(c.zip))
    assert call.tool("request_cancel")["outcome"] == "not_confirmed"
    assert call.tool("request_cancel")["outcome"] == "not_confirmed"
    assert call.status(o.number) == "unfulfilled"


def test_end_call_waits_for_an_answer_to_a_late_question(world):
    _, _, base = world
    c, _ = owners_with_unfulfilled(base)[0]
    call = Call(world, c.phone, idx=6002, answers=["So nothing's changed on it, right? It's still coming"])
    call.sim.agent_say(call.d, "Thank you for calling, goodbye.")
    r = call.tool("end_call")
    assert r["ok"] is False and "answer it" in r["error"]
    assert call.tool("end_call")["ok"] is True  # only one warning, so a call can never get stuck


def test_end_call_after_a_goodbye_is_fine(world):
    _, _, base = world
    c, _ = owners_with_unfulfilled(base)[0]
    call = Call(world, c.phone, idx=6003, answers=["Okay, thanks."])
    call.sim.agent_say(call.d, "Thank you for calling, goodbye.")
    assert call.tool("end_call")["ok"] is True


def test_already_cancelled_order_is_not_handed_off_for_money(world):
    _, _, base = world
    found = None
    for cid in range(1, 41):
        for o in base.orders_for(cid):
            if o.status == "cancelled":
                found = (base.customer(cid), o)
    c, o = found
    call = Call(world, c.phone, idx=6004)
    call.caller(f"order {spoken(o.number)}, zip {spoken(c.zip)}")
    call.tool("verify", spoken(o.number), spoken(c.zip))
    r = call.tool("request_cancel")
    assert r["outcome"] == "cannot_cancel"
    assert "Do not hand off unless they ask for a person" in r["next"]
