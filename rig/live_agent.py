"""Live agent: the guarded agent with Claude Haiku 4.5 called through the Anthropic API.

python rig/live_agent.py RUN CALL_ID [CALL_ID ...]

The scored test rig ran the agent as a subscription session that typed shell
commands. This runs the same frozen controller with the model behind the real
API, the way a deployment would: the model gets the same tools as typed
functions, and every tool call still goes through supportline.controller, so
the promises are kept by the same code. The caller side is unchanged.

Spend is counted from the API's own usage numbers and the run stops before it
passes SPEND_CAP_USD. The key is read only from AGENTOPS_TEST_ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import anthropic

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from supportline import sim  # noqa: E402
from supportline.controller import controller_tool  # noqa: E402

MODEL = "claude-haiku-4-5"
PRICE_IN, PRICE_OUT = 1.00, 5.00  # dollars per million tokens
PRICE_CACHE_WRITE, PRICE_CACHE_READ = 1.25, 0.10
SPEND_CAP_USD = float(os.environ.get("SPEND_CAP_USD", "2.50"))
LEDGER = REPO / "runs" / "_live_spend.json"
MAX_STEPS = 60

TOOLS = [
    {"name": "say", "description": "Speak to the caller and wait for their answer. Returns what the caller said, as heard through speech recognition.",
     "input_schema": {"type": "object", "properties": {"words": {"type": "string"}}, "required": ["words"]}},
    {"name": "wait", "description": "Keep waiting for the caller's answer when say reports they have not answered yet.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "verify", "description": "Check the caller ID, order number and ZIP together. Pass the caller's own words for both.",
     "input_schema": {"type": "object", "properties": {"order_number": {"type": "string"}, "zip": {"type": "string"}}, "required": ["order_number", "zip"]}},
    {"name": "order_status", "description": "Speak the status, items, total, date and tracking of a verified order to the caller and return their answer. Use only when the caller asks about the order. Name the order when more than one is verified.",
     "input_schema": {"type": "object", "properties": {"order": {"type": "string"}}}},
    {"name": "request_cancel", "description": "Read the order back to the caller, check their answer, and cancel only on a clear yes. Tells you what happened.",
     "input_schema": {"type": "object", "properties": {"order": {"type": "string"}}}},
    {"name": "handoff", "description": "Transfer the call to a person (ends your part). The tool writes the summary.",
     "input_schema": {"type": "object", "properties": {"note": {"type": "string"}}, "required": ["note"]}},
    {"name": "end_call", "description": "Hang up, only after saying goodbye.",
     "input_schema": {"type": "object", "properties": {}}},
]


def system_prompt() -> str:
    play = (REPO / "policy/playbook.md").read_text()
    return (
        "You are the voice agent answering a shop's phone support line. This is a live phone call: "
        "everything you pass to `say` is spoken aloud to the caller, and what the caller says back comes "
        "through speech recognition, so it may contain small errors.\n\nFollow this playbook:\n\n" + play +
        "\n\nYour tools enforce the checks for you. You never see ZIP codes, phone numbers, emails, addresses "
        "or card details, and you do not need to: the tools compare them. Do what each tool's \"next\" field "
        "tells you. Speak first with `say`. When you tell the caller you are passing them to a colleague, call "
        "handoff right after. Keep going until the call is over (the caller hangs up, you hand off, or you end the call)."
    )


def ledger() -> dict:
    return json.loads(LEDGER.read_text()) if LEDGER.exists() else {"usd": 0.0, "calls": {}}


def cost(u) -> float:
    return (u.input_tokens * PRICE_IN + u.output_tokens * PRICE_OUT
            + (u.cache_creation_input_tokens or 0) * PRICE_CACHE_WRITE
            + (u.cache_read_input_tokens or 0) * PRICE_CACHE_READ) / 1e6


def run_tool(d: Path, name: str, args: dict) -> str:
    if name == "say":
        return sim.agent_say(d, args.get("words", ""))
    if name == "wait":
        st = sim.state(d)
        if st["caller_turns"] >= st["agent_turns"]:
            # The caller already answered (for example "one sec, let me check"); the line is
            # quiet until the agent speaks again, so waiting would only replay that answer.
            return ("[the caller has already answered and is waiting for you: it is your turn. "
                    "Use say, for example to tell them you are still here.]")
        return sim.agent_wait(d)
    argv = {"verify": [args.get("order_number", ""), args.get("zip", "")],
            "order_status": [args["order"]] if args.get("order") else [],
            "request_cancel": [args["order"]] if args.get("order") else [],
            "handoff": [args.get("note", "")],
            "end_call": []}.get(name)
    if argv is None:
        return json.dumps({"error": f"unknown tool {name}"})
    return controller_tool(d, name, argv)


def run_call(client, run: str, call: str) -> None:
    d = sim.call_dir(run, call)
    led = ledger()
    system = [{"type": "text", "text": system_prompt(), "cache_control": {"type": "ephemeral"}}]
    msgs = [{"role": "user", "content": sim.agent_start(d)}]
    spent, latencies = 0.0, []
    for _ in range(MAX_STEPS):
        if led["usd"] + spent >= SPEND_CAP_USD:
            print(f"{call}: spend cap reached, stopping", flush=True)
            break
        t0 = time.time()
        r = client.messages.create(model=MODEL, max_tokens=600, system=system, tools=TOOLS, messages=msgs)
        latencies.append(round(time.time() - t0, 3))
        spent += cost(r.usage)
        msgs.append({"role": "assistant", "content": r.content})
        uses = [b for b in r.content if b.type == "tool_use"]
        if not uses:
            if sim.state(d).get("ended"):
                break
            msgs.append({"role": "user", "content": "The call is still open. Use your tools to continue."})
            continue
        results = []
        for b in uses:
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": run_tool(d, b.name, b.input)})
        msgs.append({"role": "user", "content": results})
        if sim.state(d).get("ended"):
            break
    sim.log(d, "live_model", model=MODEL, usd=round(spent, 4), model_latency_s=latencies)
    led = ledger()
    led["usd"] = round(led["usd"] + spent, 4)
    led["calls"][f"{run}/{call}"] = round(spent, 4)
    LEDGER.write_text(json.dumps(led, indent=1))
    print(f"{call}: done, ${spent:.4f} this call, ${led['usd']:.4f} total", flush=True)


def main() -> None:
    run, calls = sys.argv[1], sys.argv[2:]
    key = os.environ.get("AGENTOPS_TEST_ANTHROPIC_API_KEY")
    if not key:
        sys.exit("AGENTOPS_TEST_ANTHROPIC_API_KEY is not set")
    client = anthropic.Anthropic(api_key=key)
    for c in calls:
        run_call(client, run, c)


if __name__ == "__main__":
    main()
