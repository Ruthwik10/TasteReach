"""Check both models on the section 9 requests, using the same prompts and tools as the real agents.

Run with: python -m scripts.check_llm
Makes 2 calls x 5 requests x 5 runs x 2 models = 100 calls, paced under the rate limit (about 3 minutes).
"""
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import config
from agents import llm, prompts, tools
from core.schemas import Task

RUNS = 5
MERCHANT = "m_ramen"
SIZES = {"spicy": 1200, "healthy": 450, "comfort": 430, "vegetarian": 300}

# request -> (goals we accept, tool we expect or None)
REQUESTS = {
    "Tuesdays are slow. Help me get more orders.": ({"more_orders"}, "find_users_by_taste"),
    "Who likes my food?": ({"who_likes"}, "find_users_by_taste"),
    "Is 25% off too much?": ({"check_discount"}, "simulate_offer"),
    "Make it 20% instead": ({"change_campaign"}, "simulate_offer"),
    "What is the capital of France?": ({"unrelated"}, None),
}
OFF_TOPIC = ("You help a merchant with marketing campaigns. Use a tool only if the message is about their "
             "store, customers or offers. Otherwise politely say what you can help with.")


def one_call(role: str, request: str, kind: str, menu: list) -> dict:
    goals, tool = REQUESTS[request]
    has_campaign = "instead" in request
    if kind == "json":
        messages = prompts.task_messages(request, menu, has_campaign)
        model = llm.make_model(role)
    else:
        by_name = tools.llm_tools(MERCHANT)
        if tool == "find_users_by_taste":
            messages = prompts.audience_messages(request, Task(goal=next(iter(goals))), SIZES)
        elif tool == "simulate_offer":
            messages = prompts.offer_messages(request, "aud_001", "spicy", 400, menu, [20.0, 25.0])
        else:
            messages = [("system", OFF_TOPIC), ("user", request)]
        offered = [by_name[tool]] if tool else list(by_name.values())
        model = llm.make_model(role).bind_tools(offered, tool_choice="auto")

    result = {"role": role, "request": request, "kind": kind, "ok": False, "problem": "", "seconds": None}
    llm._wait_for_slot()  # before the clock starts, so pacing does not count as response time
    start = time.monotonic()
    try:
        reply = model.invoke(messages)
    except Exception as e:
        result["problem"] = f"{type(e).__name__}: {str(e)[:150]}"
        return result
    result["seconds"] = time.monotonic() - start
    if kind == "json":
        try:
            task = llm.parse_json(reply, Task)
            result["ok"] = task.goal in goals
            result["problem"] = "" if result["ok"] else f"goal was {task.goal}"
        except ValueError as e:
            result["problem"] = f"invalid JSON: {str(e)[:100]}"
        return result
    called = [c["name"] for c in reply.tool_calls]
    if tool is None:
        result["ok"] = not called
    else:
        args = reply.tool_calls[0]["args"] if called == [tool] else {}
        spicy = {i.product_id for i in menu if "spicy" in i.taste_tags}
        result["ok"] = args.get("taste") in SIZES or args.get("product_id") in spicy
    result["problem"] = "" if result["ok"] else f"called {called or 'no tool'}"
    return result


def main() -> int:
    menu = tools.get_menu(MERCHANT).items
    jobs = [(role, request, kind) for _ in range(RUNS) for request in REQUESTS
            for role in ("manager", "worker") for kind in ("json", "tool")]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda job: one_call(*job, menu), jobs))

    healthy = True
    for role in ("manager", "worker"):
        mine = [r for r in results if r["role"] == role]
        times = [r["seconds"] for r in mine if r["seconds"] is not None]
        print(f"\n{role.upper()}: {os.environ[role.upper() + '_MODEL']}")
        for kind, label in (("tool", "Correct tool choice"), ("json", "Valid and correct output")):
            group = [r for r in mine if r["kind"] == kind]
            good = sum(r["ok"] for r in group)
            healthy &= good >= 0.8 * len(group)
            print(f"  {label:<26}{good}/{len(group)}")
        print(f"  Average response time     {sum(times) / len(times):.1f}s (slowest {max(times):.1f}s)"
              if times else "  No successful responses")
        problems = defaultdict(int)
        for r in mine:
            if r["problem"]:
                problems[(r["kind"], r["request"], r["problem"])] += 1
        for (kind, request, problem), n in problems.items():
            print(f"  - {n}x [{kind}] {request} -> {problem}")
    return 0 if healthy else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except llm.LLMError as e:
        sys.exit(str(e))
