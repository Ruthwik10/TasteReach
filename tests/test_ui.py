"""Phase 4: every screen opens, plans are enforced, and the manual path matches the agents."""
import re

import pytest
from streamlit.testing.v1 import AppTest

import config
from agents import graph
from core import campaigns
from tests.test_agents import FakeModel

APP = str(config.ROOT / "app.py")
SCREENS = ["home", "ask", "create_campaign", "customers", "campaigns", "my_store", "proof", "customer_view"]


def everything(at) -> str:
    return "\n".join(str(getattr(e, "value", "")) + str(getattr(e, "label", "")) for e in at.main)


def open_app(page="home", merchant="m_ramen"):
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["merchant_id"] = merchant
    at.run()
    return at.switch_page(f"screens/{page}.py").run()


def button(at, label):
    return next(b for b in at.button if b.label == label)


@pytest.mark.parametrize("merchant", ["m_ramen", "m_threads", "m_ride"])
@pytest.mark.parametrize("page", SCREENS)
def test_every_screen_opens(app_db, page, merchant):
    at = open_app(page, merchant)
    assert not at.exception and not at.error
    text = everything(at)
    assert "Demo with synthetic data" in text
    assert not re.search(r"u_\d{5}|user_id", text)


@pytest.mark.parametrize("page", ["ask", "create_campaign", "customers"])
def test_basic_plan_sees_the_upgrade_message(app_db, page):
    assert "part of the Pro plan" in everything(open_app(page, "m_green"))


def test_full_chat_demo_and_same_numbers_by_hand(app_db, monkeypatch):
    monkeypatch.setattr(graph.Models.__init__, "__defaults__", (lambda role: FakeModel([]),))
    at = open_app("ask")
    button(at, "Tuesdays are slow. Help me get more orders.").click().run()
    chat = {m.label: m.value for m in at.metric}
    assert chat == {"People reached": "400", "Expected orders": "about 24", "Expected profit": "$149.76"}
    at.chat_input[0].set_value("Make it 20% instead").run()
    assert at.metric[2].value == "$143.52"
    assert campaigns.list_campaigns("m_ramen") == []
    button(at, "Approve").click().run()
    assert not at.exception and not at.error
    assert len(campaigns.list_campaigns("m_ramen")) == 1

    at = open_app("create_campaign")
    assert {m.label: m.value for m in at.metric} == chat
    at.slider[0].set_value(20).run()
    assert at.metric[2].value == "$143.52"


def test_reset_clears_campaigns(app_db):
    at = open_app("create_campaign")
    button(at, "Approve").click().run()
    assert len(campaigns.list_campaigns("m_ramen")) == 1
    next(b for b in at.sidebar.button if b.label == "Yes, reset everything").click().run()
    assert not at.exception
    assert campaigns.list_campaigns("m_ramen") == []


def test_draft_duplicate_pause_resume(app_db):
    at = open_app("create_campaign")
    button(at, "Save as draft").click().run()
    assert campaigns.list_campaigns("m_ramen") == []
    at = at.switch_page("screens/campaigns.py").run()
    button(at, "Approve").click().run()
    assert campaigns.list_campaigns("m_ramen")[0]["status"] == "approved"
    button(at, "Pause").click().run()
    button(at, "Resume").click().run()
    button(at, "Duplicate").click().run()
    assert not at.exception and not at.error
    assert len(campaigns.list_campaigns("m_ramen")) == 1  # the copy is only a draft
    button(at, "Approve").click().run()
    assert len(campaigns.list_campaigns("m_ramen")) == 2


def test_proof_shows_the_note_and_the_failure(app_db):
    at = open_app("proof")
    button(at, "Run the check").click().run()
    assert not at.exception and not at.error
    text = everything(at)
    assert "That needs a pilot with a control group." in text
    assert "Why the group size is off" in text
