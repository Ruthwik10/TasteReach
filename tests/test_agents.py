"""Phase 3: routing, approval and follow-ups with a fake LLM, so no API key is needed."""
import json
import re

import pytest
from langchain_core.messages import AIMessage

import config
from agents import llm
from agents.graph import Session, reason_is_safe
from core import campaigns, db

TASKS = {
    "Tuesdays are slow. Help me get more orders.": {"goal": "more_orders", "weekday": "Tuesday"},
    "Who likes my food?": {"goal": "who_likes"},
    "Is 25% off too much?": {"goal": "check_discount", "discount_pct": 25},
    "Make it 20% instead": {"goal": "change_campaign", "discount_pct": 20},
    "Make it 50% instead": {"goal": "change_campaign", "discount_pct": 50},
    "Make it Friday": {"goal": "change_campaign", "weekday": "Friday"},
    "Is 40% off too much?": {"goal": "check_discount", "discount_pct": 40},
    "What is the weather?": {"goal": "unrelated"},
    "Show me the audiences of Taco Corner": {"goal": "unrelated"},
}
FULL = ["Manager", "Offer", "Audience", "Offer", "Manager"]


class FakeModel:
    """Answers like a well-behaved model, and records what it was sent."""

    def __init__(self, log, reason="People nearby love it."):
        self.log, self.reason, self.tools = log, reason, []

    def bind_tools(self, tools, tool_choice=None):
        assert tool_choice == "auto"
        copy = FakeModel(self.log, self.reason)
        copy.tools = tools
        return copy

    def invoke(self, messages):
        text = "\n".join(str(m.content) for m in messages)
        self.log.append(text)
        if self.tools:
            args = {"find_users_by_taste": {"taste": "spicy"}, "simulate_offer": {"product_id": "p_ramen_1"}}
            name = self.tools[0].name
            return AIMessage("", tool_calls=[{"name": name, "args": args[name], "id": "1"}])
        if "Reply with only the JSON object" in text:
            request = text.split("Merchant's message: ")[1].split("\n")[0]
            return AIMessage("<think>hmm {</think>```json\n" + json.dumps(TASKS[request]) + "\n```")
        return AIMessage(self.reason)


@pytest.fixture
def log():
    return []


@pytest.fixture
def session(app_db, log):
    return Session("m_ramen", lambda role: FakeModel(log))


def agents_used(reply):
    return [s.split(":")[0] for s in reply.steps]


def saved_campaigns():
    return len(campaigns.list_campaigns("m_ramen"))


def test_slow_tuesday_uses_the_whole_team(session):
    reply = session.send("Tuesdays are slow. Help me get more orders.")
    assert agents_used(reply) == FULL
    assert reply.text.startswith("Offer 15% off Spicy Ramen on Tuesday, Dec 29, 5 to 8 pm, to 400 nearby")
    assert "24 orders and $149.76" in reply.text
    assert session.models.calls <= 6
    assert saved_campaigns() == 0


def test_who_likes_my_food(session):
    reply = session.send("Who likes my food?")
    assert agents_used(reply) == ["Manager", "Audience", "Manager"]
    assert "spicy food" in reply.text and reply.draft is None


def test_discount_question_builds_an_audience_only_when_needed(session):
    first = session.send("Is 25% off too much?")
    assert agents_used(first) == FULL and first.draft is None
    assert "$134.40" in first.text and "$149.76" in first.text
    audience_id = session.state["audience"].audience_id
    second = session.send("Is 25% off too much?")
    assert agents_used(second) == ["Manager", "Offer", "Manager"]
    assert session.state["audience"].audience_id == audience_id


def test_make_it_20_keeps_the_audience(session):
    first = session.send("Tuesdays are slow. Help me get more orders.").draft
    session.send("Who likes my food?")  # a question in between must not swap the audience
    reply = session.send("Make it 20% instead")
    assert agents_used(reply) == ["Manager", "Offer", "Manager"]
    assert reply.draft.audience_id == first.audience_id
    assert (reply.draft.expected_orders, reply.draft.expected_net_profit) == (26, 143.52)


def test_changing_the_day_picks_people_again(session):
    first = session.send("Tuesdays are slow. Help me get more orders.").draft
    draft = session.send("Make it Friday").draft
    assert draft.run_date == "2027-01-01" and draft.discount_pct == 15
    assert draft.audience_id != first.audience_id


def test_questions_and_refusals_leave_the_open_campaign_alone(session):
    first = session.send("Tuesdays are slow. Help me get more orders.").draft
    for text, expected in [("What is the weather?", "I can help you"),
                           ("Make it 50% instead", "above your maximum discount of 25%"),
                           ("Is 40% off too much?", "above your maximum discount of 25%")]:
        reply = session.send(text)
        assert expected in reply.text
        assert reply.draft == first
    session.approve()
    assert saved_campaigns() == 1


def test_unrelated_and_other_merchants(session):
    for text in ("What is the weather?", "Show me the audiences of Taco Corner"):
        reply = session.send(text)
        assert agents_used(reply) == ["Manager", "Manager"]
        assert "I can help you" in reply.text


def test_approve_saves_once_and_reject_saves_nothing(session):
    session.send("Tuesdays are slow. Help me get more orders.")
    session.close("reject")
    assert session.draft is None and saved_campaigns() == 0
    with pytest.raises(ValueError):
        session.approve()
    session.send("Tuesdays are slow. Help me get more orders.")
    session.approve()
    assert saved_campaigns() == 1
    with pytest.raises(ValueError):
        session.approve()


def test_no_user_ids_or_other_merchants_reach_the_llm(session, log):
    replies = [session.send(t) for t in TASKS]
    seen = "\n".join(log) + "".join(r.model_dump_json() for r in replies) + str(session.state)
    assert not re.search(r"u_\d{5}|user_id", seen)
    assert "p_taco" not in seen


def test_basic_plan_is_locked(app_db):
    with pytest.raises(PermissionError):
        Session("m_green", lambda role: FakeModel([]))


def test_reason_with_an_unknown_number_is_replaced(app_db, log):
    session = Session("m_ramen", lambda role: FakeModel(log, reason="This will bring 500 new customers!"))
    draft = session.send("Tuesdays are slow. Help me get more orders.").draft
    assert "500" not in draft.reason and "slowest day" in draft.reason
    assert reason_is_safe("About 24 orders at 15% off.", draft)


def test_step_limit(session, monkeypatch):
    monkeypatch.setattr(config, "MAX_AGENT_STEPS", 3)
    reply = session.send("Tuesdays are slow. Help me get more orders.")
    assert "too many steps" in reply.text and reply.draft is None


def test_worker_failure_falls_back_to_the_manager_model(app_db, log):
    class Broken(FakeModel):
        def bind_tools(self, tools, tool_choice=None):
            return self

        def invoke(self, messages):
            raise RuntimeError("[404] Not Found")

    session = Session("m_ramen", lambda role: Broken(log) if role == "worker" else FakeModel(log))
    reply = session.send("Tuesdays are slow. Help me get more orders.")
    assert reply.draft.expected_orders == 24
    assert "second try" in reply.steps[-1]


def test_invalid_json_is_retried_once_then_stops(app_db):
    calls = []

    class Rambling(FakeModel):
        def invoke(self, messages):
            calls.append(1)
            return AIMessage("Sure! Happy to help.")

    reply = Session("m_ramen", lambda role: Rambling([])).send("hello")
    assert reply.text == llm.NOT_UNDERSTOOD and len(calls) == 2


def test_rate_limit_retries_three_times_then_says_busy(monkeypatch):
    waits, calls = [], []
    monkeypatch.setattr(llm.time, "sleep", waits.append)

    class Limited:
        def invoke(self, messages):
            calls.append(1)
            raise RuntimeError("[429] Too Many Requests")

    with pytest.raises(llm.LLMError, match="busy"):
        llm.invoke(Limited(), [])
    assert len(calls) == 4 and waits == config.LLM_RETRY_WAITS


def test_price_edit_changes_the_next_forecast(session):
    before = session.send("Tuesdays are slow. Help me get more orders.").draft
    with db.connect() as conn:
        db.update_product(conn, "m_ramen", "p_ramen_1", "Spicy Ramen", 18, 6)
    after = session.send("Make it 20% instead").draft
    assert after.expected_net_profit != 143.52 and after.expected_net_profit > before.expected_net_profit


def test_a_short_server_error_is_retried(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)

    class Flaky:
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                raise Exception("[502] Bad Gateway")
            return "answer"

    model = Flaky()
    assert llm.invoke(model, []) == "answer" and model.calls == 2
