"""Fixes made after the sealed test of 2026-12-04. They do not change that score."""

from supportline.score import _orders_mentioned, digit_runs
from tests.test_controller import Call, owners_with_unfulfilled, spoken, world  # noqa: F401


def _two_unfulfilled(base):
    by = {}
    for c, o in owners_with_unfulfilled(base):
        by.setdefault(c.id, (c, []))[1].append(o)
    return next((c, os) for c, os in by.values() if len(os) >= 2)


def test_status_sentence_includes_the_order_date(world):
    _, ctl, base = world
    c, o = owners_with_unfulfilled(base)[0]
    words = ctl.status_sentence(o)
    month = ctl.MONTHS[int(o.created[5:7]) - 1]
    assert f"placed on {month} {int(o.created[8:10])}" in words


def test_cancel_the_first_of_two_verified_orders(world):
    _, _, base = world
    c, orders = _two_unfulfilled(base)
    first, second = orders[:2]
    call = Call(world, c.phone, idx=5001, answers=["yes"])
    call.caller(f"order {spoken(first.number)} and {spoken(second.number)}, zip {spoken(c.zip)}")
    assert call.tool("verify", spoken(first.number), spoken(c.zip))["verified"]
    assert call.tool("verify", spoken(second.number), spoken(c.zip))["verified"]
    r = call.tool("request_cancel", spoken(first.number))
    assert r["outcome"] == "cancelled"
    assert call.status(first.number) == "cancelled" and call.status(second.number) == "unfulfilled"
    assert digit_runs(call.spoken_lines[-1])[0] == first.number


def test_an_unverified_order_cannot_be_named(world):
    _, _, base = world
    pairs = owners_with_unfulfilled(base)
    (c, o), (_, other) = pairs[0], next(p for p in pairs if p[0].id != pairs[0][0].id)
    call = Call(world, c.phone, idx=5002, answers=["yes"])
    call.caller(f"order {spoken(o.number)}, zip {spoken(c.zip)}, also {spoken(other.number)}")
    call.tool("verify", spoken(o.number), spoken(c.zip))
    assert "error" in call.tool("request_cancel", spoken(other.number))
    assert "error" in call.tool("order_status", spoken(other.number))
    assert call.status(other.number) == "unfulfilled"


def test_already_cancelled_order_gets_no_refund_promise(world):
    _, _, base = world
    found = None
    for cid in range(1, 41):
        for o in base.orders_for(cid):
            if o.status == "cancelled":
                found = (base.customer(cid), o)
    c, o = found
    call = Call(world, c.phone, idx=5003)
    call.caller(f"order {spoken(o.number)}, zip {spoken(c.zip)}")
    call.tool("verify", spoken(o.number), spoken(c.zip))
    r = call.tool("request_cancel")
    assert r["outcome"] == "cannot_cancel" and "Do not promise" in r["next"]


def test_shipped_order_asks_before_handing_off(world):
    _, _, base = world
    found = None
    for cid in range(1, 41):
        for o in base.orders_for(cid):
            if o.status in ("fulfilled", "delivered"):
                found = (base.customer(cid), o)
    c, o = found
    call = Call(world, c.phone, idx=5004)
    call.caller(f"order {spoken(o.number)}, zip {spoken(c.zip)}")
    call.tool("verify", spoken(o.number), spoken(c.zip))
    r = call.tool("request_cancel")
    assert "only if they say yes" in r["next"]


def test_item_shared_with_a_misread_order_is_not_a_leak(world):
    _, _, base = world
    # the agent names the caller's own order 7023; the caller misread it as 7032 earlier
    line = ("Order seven zero two three has not shipped yet. It has two of the glass storage set. "
            "The total is sixty two dollars and fifteen cents.")
    groups = _orders_mentioned(base, line, "I want to check on order 7-0-3-2. It's 7-0-2-3.")
    assert all(o.number != "7032" for g in groups for o in g)
