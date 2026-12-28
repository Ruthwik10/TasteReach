"""The agent team: Manager, Audience and Offer, wired with LangGraph.

The LLM makes four choices: what the request means, which taste, which product, and the wording of the reason.
Code does everything else, including every number.

Run with: python -m agents.graph
"""
import re
import uuid
from datetime import date
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel

import config
from agents import prompts, tools
from agents.llm import LLMError, Models
from core import campaigns, db, ranking
from core.schemas import AudienceResult, CampaignDraft, MenuItem, MerchantProfile, OfferResult, OfferRow, Task, ToolError


SAVED_TYPES = [Task, AudienceResult, OfferResult, OfferRow, CampaignDraft, MenuItem, MerchantProfile]


class CampaignState(TypedDict, total=False):
    messages: list[dict]           # {"role": "merchant" or "assistant", "text": ...}
    merchant_id: str               # set by the session
    task: Task | None
    audience: AudienceResult | None
    offer: OfferResult | None
    draft: CampaignDraft | None    # the latest campaign, kept for follow-ups
    draft_audience: AudienceResult # the audience that belongs to the draft
    decision: str | None           # None while a draft waits for the merchant
    menu: list[MenuItem]
    profile: MerchantProfile
    steps: list[str]               # shown under "How we got this"


class Stop(Exception):
    """End this request with a message for the merchant."""


def _request(state) -> str:
    return next(m["text"] for m in reversed(state["messages"]) if m["role"] == "merchant")


def _waiting(state) -> bool:
    return state.get("draft") is not None and state.get("decision") is None


def _say(state, text: str) -> list[dict]:
    return [*state["messages"], {"role": "assistant", "text": text}]


def _ok(result):
    if isinstance(result, ToolError):
        raise Stop(result.error)
    return result


def _weekday(state) -> str:
    return state["task"].weekday or state["profile"].slowest_day


def reason_is_safe(reason: str, draft: CampaignDraft) -> bool:
    """Every number in the LLM's reason must already be in the campaign."""
    allowed = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", campaigns.describe(draft).replace(",", ""))}
    numbers = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", reason.replace(",", ""))}
    return 0 < len(reason) <= 300 and "\n" not in reason and numbers <= allowed


def template_reason(draft: CampaignDraft, weekday: str, profile: MerchantProfile) -> str:
    day = f"{weekday} is your slowest day, and" if weekday == profile.slowest_day else "This is when"
    return f"{day} {campaigns.people(draft.taste)} are most active at this time."


def build_graph(models: Models):
    def step(name, func):
        """Run one step. `func` returns (state update, note, next step).

        Counts steps, and turns any expected problem into a friendly message.
        """
        def run(state):
            steps = state.get("steps") or []
            if len(steps) >= config.MAX_AGENT_STEPS:
                text = "That took too many steps, so we stopped. Please try a simpler request."
            else:
                try:
                    update, note, goto = func(state)
                    return Command(goto=goto, update={**update, "steps": [*steps, f"{name}: {note}"]})
                except (Stop, LLMError) as e:
                    text = str(e)
            goto = "approval" if _waiting(state) else END  # an earlier draft is still open
            return Command(goto=goto, update={"messages": _say(state, text), "steps": [*steps, f"{name}: {text}"]})
        return run

    def understand(state):
        merchant_id = state["merchant_id"]
        menu, profile = tools.get_menu(merchant_id).items, tools.get_merchant_profile(merchant_id)
        draft = state.get("draft")
        task = models.structured("manager", prompts.task_messages(_request(state), menu, draft is not None), Task)

        # Only keep a product or taste that is really this merchant's
        tastes = {t for i in menu for t in i.taste_tags}
        product = next((i for i in menu if task.product and i.name.lower() == task.product.lower()), None)
        task.product = product.name if product else None
        task.taste = task.taste.lower() if task.taste and task.taste.lower() in tastes else None
        if product and task.taste not in product.taste_tags:
            task.taste = product.taste_tags[0]
        if task.goal == "change_campaign":
            if draft is None:
                task.goal = "more_orders"
            else:  # keep everything the merchant did not change
                same_taste = task.taste in (None, draft.taste)
                run_day = config.WEEKDAYS[date.fromisoformat(draft.run_date).weekday()]
                task.weekday = task.weekday or run_day
                task.discount_pct = task.discount_pct or draft.discount_pct
                task.taste = task.taste or draft.taste
                task.product = task.product or (draft.product if same_taste else None)
        update = {"task": task, "menu": menu, "profile": profile}
        saved = state.get("audience")
        goto = "menu"
        if task.goal == "unrelated":
            goto = "answer"
        elif task.goal == "who_likes":
            goto = "audience"
        elif task.goal == "check_discount" and saved and task.taste in (None, saved.taste):
            goto = "offer"
        elif (task.goal == "change_campaign" and task.taste == draft.taste
              and campaigns.next_run_date(task.weekday).isoformat() == draft.run_date):
            goto = "offer"  # same people, so keep the same audience_id
            update["audience"] = state["draft_audience"]
        return update, f"understood the request as \"{task.goal.replace('_', ' ')}\"", goto

    def read_menu(state):
        return {}, f"read the {len(state['menu'])} products in the store", "audience"

    def audience(state):
        merchant_id, task = state["merchant_id"], state["task"]

        def run(args):
            result = tools.find_users_by_taste(merchant_id, str(args.get("taste", "")))
            return (None, result.error) if isinstance(result, ToolError) else (result, None)

        if task.taste:  # already decided, so there is nothing to choose
            found = _ok(tools.find_users_by_taste(merchant_id, task.taste))
        else:
            with db.connect() as conn:
                tastes = sorted({t for i in state["menu"] for t in i.taste_tags})
                sizes = {t: n for t, n in ranking.taste_sizes(conn, merchant_id, tastes).items()
                         if n >= config.MIN_AUDIENCE_SIZE}
            if not sizes:
                raise Stop(tools.TOO_SMALL.error)
            found = models.tool_call("worker", prompts.audience_messages(_request(state), task, sizes),
                                     tools.llm_tools(merchant_id)["find_users_by_taste"], run)
        weekday = None if task.goal == "who_likes" else _weekday(state)
        found.selected = _ok(tools.rank_users(merchant_id, found.audience_id, weekday)).selected
        return {"audience": found}, (f"found {found.matched:,} nearby {campaigns.people(found.taste)} "
                                     f"and picked the best {found.selected:,}"), (
            "answer" if task.goal == "who_likes" else "offer")

    def offer(state):
        merchant_id, task, group = state["merchant_id"], state["task"], state["audience"]
        low, high = config.DISCOUNTS_TO_TEST[0], config.DISCOUNTS_TO_TEST[-1]
        if task.discount_pct is None:
            discounts = config.DISCOUNTS_TO_TEST
        elif task.goal == "check_discount":  # compare it with the usual options
            extra = [task.discount_pct] if low <= task.discount_pct <= high else []
            discounts = sorted({*config.DISCOUNTS_TO_TEST, *extra})
        else:
            discounts = [task.discount_pct]
        fits = {i.product_id: i for i in state["menu"] if group.taste in i.taste_tags}

        def simulate(product_id):
            return tools.simulate_offer(merchant_id, product_id, group.audience_id, discounts)

        def run(args):
            # The model chooses the product. The audience and discounts are already fixed by code.
            if args.get("product_id") not in fits:
                return None, f"Choose a product_id tagged '{group.taste}': {', '.join(fits)}."
            return _ok(simulate(args["product_id"])), None

        wanted = task.product
        if not wanted and task.goal == "check_discount" and state.get("offer"):
            wanted = state["offer"].product
        chosen = next((i for i in fits.values() if i.name == wanted), None)
        if chosen:
            result = _ok(simulate(chosen.product_id))
        else:
            messages = prompts.offer_messages(_request(state), group.audience_id, group.taste, group.selected,
                                              state["menu"], discounts)
            result = models.tool_call("worker", messages, tools.llm_tools(merchant_id)["simulate_offer"], run)
        tested = ", ".join(f"{r.discount_pct:g}%" for r in result.rows)
        best = f"; {result.best.discount_pct:g}% earns the most of these" if len(result.rows) > 1 else ""
        return {"offer": result}, f"tested {tested} off {result.product}{best}", (
            "answer" if task.goal == "check_discount" else "present")

    def present(state):
        weekday, profile = _weekday(state), state["profile"]
        draft = campaigns.build_draft(state["audience"], state["offer"], weekday)
        note = "wrote up the campaign"
        try:
            draft.reason = models.text("manager", prompts.reason_messages(draft, weekday, profile))
        except LLMError:
            draft.reason = ""
        if not reason_is_safe(draft.reason, draft):
            draft.reason = template_reason(draft, weekday, profile)
            note += " with a standard reason"
        return ({"draft": draft, "draft_audience": state["audience"], "decision": None,
                 "messages": _say(state, campaigns.describe(draft))}, note, "approval")

    def answer(state):
        task = state["task"]
        if task.goal == "who_likes":
            a = state["audience"]
            text = (f"About {a.matched:,} people near you like {config.TASTE_LABELS.get(a.taste, a.taste)}. "
                    f"They are most active from {campaigns.format_hours(*a.best_time.split('-'))}. "
                    f"Would you like a campaign for them?")
        elif task.goal == "check_discount":
            text = _compare(state["offer"], task.discount_pct, state["profile"].max_discount_pct)
        else:
            text = prompts.HELP
        return {"messages": _say(state, text)}, "answered the question", "approval" if _waiting(state) else END

    def approval(state):
        """Wait here for the merchant. Typing a new message counts as an edit."""
        reply = tools.request_approval(state["draft"])
        if reply["decision"] == "edit" and reply.get("text"):
            return Command(goto="understand", update={
                "messages": [*state["messages"], {"role": "merchant", "text": reply["text"]}], "steps": []})
        return Command(goto=END, update={"decision": reply["decision"]})

    graph = StateGraph(CampaignState)
    graph.add_node("understand", step("Manager", understand), destinations=("menu", "audience", "offer", "answer", "approval", END))
    graph.add_node("menu", step("Offer", read_menu), destinations=("audience", "approval", END))
    graph.add_node("audience", step("Audience", audience), destinations=("offer", "answer", "approval", END))
    graph.add_node("offer", step("Offer", offer), destinations=("present", "answer", "approval", END))
    graph.add_node("present", step("Manager", present), destinations=("approval", END))
    graph.add_node("answer", step("Manager", answer), destinations=("approval", END))
    graph.add_node("approval", approval, destinations=("understand", END))
    graph.add_edge(START, "understand")
    serde = JsonPlusSerializer(allowed_msgpack_modules=SAVED_TYPES)
    return graph.compile(checkpointer=InMemorySaver(serde=serde))


def _compare(offer: OfferResult, asked: float | None, max_discount: float) -> str:
    best = offer.best
    summary = (f"{best.discount_pct:g}% off {offer.product} earns the most: about {best.orders} orders and "
               f"{campaigns.money(best.net_profit)} profit after our commission.")
    if asked is None:
        return summary
    if asked > max_discount:
        return f"Yes, {asked:g}% is above your maximum discount of {max_discount:g}%. {summary}"
    row = next((r for r in offer.rows if r.discount_pct == asked), None)
    if row is None or row.discount_pct == best.discount_pct:
        return summary
    if not row.valid:
        return f"Yes. {row.reason} {summary}"
    size = "more than you need" if asked > best.discount_pct else "a little low"
    return (f"{asked:g}% is allowed, but it is {size}. It brings about {row.orders} orders and "
            f"{campaigns.money(row.net_profit)} profit. {summary}")


class Reply(BaseModel):
    text: str
    draft: CampaignDraft | None  # set while a campaign waits for approval
    steps: list[str]


class Session:
    """One merchant's conversation. The app talks to the agents only through this."""

    def __init__(self, merchant_id: str, make_model=None):
        with db.connect() as conn:
            if db.get_merchant(conn, merchant_id).plan != "pro":
                raise PermissionError("The agent team is part of the Pro plan.")
        self.merchant_id = merchant_id
        self.models = Models(make_model) if make_model else Models()
        self._graph = build_graph(self.models)
        self._config = {"configurable": {"thread_id": uuid.uuid4().hex}}

    @property
    def state(self) -> dict:
        return self._graph.get_state(self._config).values

    @property
    def draft(self) -> CampaignDraft | None:
        """The campaign waiting for approval, if any."""
        return self.state["draft"] if _waiting(self.state) else None

    def send(self, text: str) -> Reply:
        self.models.calls, self.models.notes = 0, []
        if self._graph.get_state(self._config).next:  # paused at approval
            self._graph.invoke(Command(resume={"decision": "edit", "text": text}), self._config)
        else:
            history = self.state.get("messages", [])
            self._graph.invoke({"merchant_id": self.merchant_id, "steps": [],
                                "messages": [*history, {"role": "merchant", "text": text}]}, self._config)
        state = self.state
        return Reply(text=state["messages"][-1]["text"], draft=self.draft, steps=[*state["steps"], *self.models.notes])

    def approve(self) -> str:
        """Save the waiting campaign. If saving is refused, the draft stays open."""
        draft = self.draft
        if draft is None:
            raise ValueError("There is no campaign waiting for approval.")
        campaign_id = campaigns.save_campaign(self.merchant_id, draft, "approve")
        self._graph.invoke(Command(resume={"decision": "approve"}), self._config)
        return campaign_id

    def close(self, decision: str) -> None:
        """Reject the waiting campaign, or take it away to edit by hand."""
        if self.draft is not None:
            self._graph.invoke(Command(resume={"decision": decision}), self._config)


def main() -> None:
    session = Session("m_ramen")
    print("Ramen House. Type a request, or: approve, reject, quit")
    while (text := input("\n> ").strip()) not in ("quit", "exit"):
        if not text:
            continue
        try:
            if text == "approve":
                print(f"Saved as {session.approve()}.")
            elif text == "reject":
                session.close("reject")
                print("Rejected. Nothing was saved.")
            else:
                reply = session.send(text)
                print("\n".join(f"  [{s}]" for s in reply.steps))
                print(reply.text)
                if reply.draft:
                    print(f"Why: {reply.draft.reason}\nApprove | Edit | Reject")
        except ValueError as e:
            print(e)


if __name__ == "__main__":
    main()
