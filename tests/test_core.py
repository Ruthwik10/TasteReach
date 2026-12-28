"""Phase 2: offer math, tools, campaigns and proof, with no LLM."""
import re
from pathlib import Path

import pytest

import config
from agents import tools
from core import campaigns, db
from core.economics import forecast
from core.evaluation import evaluate
from core.schemas import ToolError

ROOT = Path(__file__).parent.parent


def ramen_audience(weekday="Tuesday"):
    audience = tools.find_users_by_taste("m_ramen", "spicy")
    audience.selected = tools.rank_users("m_ramen", audience.audience_id, weekday).selected
    return audience


def ramen_draft(discounts=None):
    audience = ramen_audience()
    offer = tools.simulate_offer("m_ramen", "p_ramen_1", audience.audience_id, discounts)
    return campaigns.build_draft(audience, offer, "Tuesday")


def count(table):
    with db.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# --- Offer math ---
@pytest.mark.parametrize("discount, orders, sales, gross, commission, net", [
    (10, 16, 230.40, 134.40, 23.04, 111.36),
    (15, 24, 326.40, 182.40, 32.64, 149.76),
    (20, 26, 332.80, 176.80, 33.28, 143.52),
    (25, 28, 336.00, 168.00, 33.60, 134.40),
])
def test_offer_math_matches_the_spec(discount, orders, sales, gross, commission, net):
    row = forecast(16, 6, discount, 400)
    assert (row.orders, row.sales, row.gross_profit, row.commission, row.net_profit) == (
        orders, sales, gross, commission, net)


def test_response_rate_is_interpolated_but_never_extrapolated():
    assert forecast(16, 6, 12.5, 400).orders == 20
    for discount in (4, 26):
        with pytest.raises(ValueError):
            forecast(16, 6, discount, 400)


# --- Tools ---
def test_full_tool_chain_gives_the_demo_campaign(app_db):
    draft = ramen_draft()
    assert campaigns.describe(draft) == (
        "Offer 15% off Spicy Ramen on Tuesday, Dec 29, 5 to 8 pm, to 400 nearby people who like spicy food. "
        "Expect about 24 orders and $149.76 profit after our commission.")


def test_audience_members_all_gave_consent_and_live_nearby(app_db):
    audience = ramen_audience()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT u.consent, u.area FROM audience_members JOIN users u USING (user_id) WHERE audience_id = ?",
            (audience.audience_id,)).fetchall()
        served = db.get_merchant(conn, "m_ramen").served_areas
    assert len(rows) == audience.matched
    assert all(r["consent"] == 1 and r["area"] in served for r in rows)


def test_tools_never_return_user_ids(app_db):
    audience = ramen_audience()
    outputs = [audience, tools.get_menu("m_ramen"), tools.get_merchant_profile("m_ramen"),
               tools.rank_users("m_ramen", audience.audience_id),
               tools.simulate_offer("m_ramen", "p_ramen_1", audience.audience_id)]
    assert not any(re.search(r"u_\d{5}|user_id", o.model_dump_json()) for o in outputs)


def test_the_llm_cannot_set_merchant_id(app_db):
    for tool in tools.llm_tools("m_ramen").values():
        assert "merchant_id" not in tool.args
    menu = tools.llm_tools("m_ramen")["get_menu"].invoke({"merchant_id": "m_taco"})
    assert {i.product_id.split("_")[1] for i in menu.items} == {"ramen"}


def test_merchants_cannot_reach_each_other(app_db):
    draft = ramen_draft()
    campaign_id = campaigns.save_campaign("m_ramen", draft, "approve")
    assert isinstance(tools.rank_users("m_taco", draft.audience_id), ToolError)
    assert isinstance(tools.simulate_offer("m_taco", "p_taco_1", draft.audience_id), ToolError)
    assert isinstance(tools.simulate_offer("m_ramen", "p_taco_1", draft.audience_id), ToolError)
    assert campaigns.list_campaigns("m_taco") == []
    assert campaigns.list_actions("m_taco") == []
    with pytest.raises(ValueError):
        campaigns.change_status("m_taco", campaign_id, "pause")
    with pytest.raises(ValueError):
        campaigns.save_campaign("m_taco", draft, "approve")
    with db.connect() as conn, pytest.raises(ValueError):
        db.update_product(conn, "m_taco", "p_ramen_1", "Mine now", 1, 0.5)


def test_discount_above_the_maximum_is_refused_with_a_reason(app_db):
    with db.connect() as conn:
        db.update_limits(conn, "m_ramen", 40, 15)
    audience = ramen_audience()
    result = tools.simulate_offer("m_ramen", "p_ramen_1", audience.audience_id, [20])
    assert isinstance(result, ToolError) and "maximum discount of 15%" in result.error


def test_minimum_margin_is_respected(app_db):
    with db.connect() as conn:
        db.update_limits(conn, "m_ramen", 57, 25)  # 15% off leaves 55.9%
    result = tools.simulate_offer("m_ramen", "p_ramen_1", ramen_audience().audience_id)
    assert result.best.discount_pct == 10


def test_small_groups_are_refused_without_a_count(app_db, monkeypatch):
    audience = ramen_audience()
    assert tools.rank_users("m_ramen", audience.audience_id, limit=49) == tools.TOO_SMALL
    monkeypatch.setattr(config, "MATCH_MIN_ACTIONS", 25)
    before = count("audiences")
    assert tools.find_users_by_taste("m_ramen", "spicy") == tools.TOO_SMALL
    assert not re.search(r"\d", tools.TOO_SMALL.error)
    assert count("audiences") == before


def test_bad_input_returns_an_error(app_db):
    assert isinstance(tools.find_users_by_taste("m_ramen", "sneakers"), ToolError)
    assert isinstance(tools.rank_users("m_ramen", "aud_999"), ToolError)
    assert isinstance(tools.simulate_offer("m_ramen", "p_ramen_1", ramen_audience().audience_id, [90]), ToolError)


# --- Campaigns ---
def test_nothing_is_saved_without_approval(app_db):
    draft = ramen_draft()
    for decision in ("reject", "edit", "", None):
        with pytest.raises(PermissionError):
            campaigns.save_campaign("m_ramen", draft, decision)
    assert count("campaigns") == 0
    campaigns.save_campaign("m_ramen", draft, "approve")
    assert count("campaigns") == 1
    assert campaigns.list_actions("m_ramen")[0]["action"] == "campaign_approved"


def test_pause_resume_cancel(app_db):
    campaign_id = campaigns.save_campaign("m_ramen", ramen_draft(), "approve")
    assert campaigns.change_status("m_ramen", campaign_id, "pause") == "paused"
    assert campaigns.change_status("m_ramen", campaign_id, "resume") == "approved"
    assert campaigns.change_status("m_ramen", campaign_id, "cancel") == "cancelled"
    with pytest.raises(ValueError):
        campaigns.change_status("m_ramen", campaign_id, "resume")


def test_price_change_moves_the_forecast_and_blocks_old_drafts(app_db):
    old = ramen_draft()
    with db.connect() as conn:
        db.update_product(conn, "m_ramen", "p_ramen_1", "Spicy Ramen", 20, 6)
    assert ramen_draft([15]).expected_net_profit > old.expected_net_profit
    with pytest.raises(ValueError, match="changed"):
        campaigns.save_campaign("m_ramen", old, "approve")


# --- Proof ---
def test_proof_targets(app_db):
    e = evaluate("m_ramen", "spicy", "Tuesday", 15)
    assert e.selected == 400 and e.forecast_orders == 24
    assert e.precision >= 0.75
    ours, _, random_group = e.groups
    assert ours.mean_orders >= 1.5 * random_group.mean_orders
    passed = {c.name: c.passed for c in e.patterns}
    assert passed["Slowest day"] and passed["Best time window"] and passed["Top taste"]
    # "Size of taste group" is reported on the Proof page as it comes out. It is not a required target.


def test_only_evaluation_reads_the_answer_key():
    allowed = {"core/evaluation.py", "data/generate_data.py", "config.py"}  # reads, creates, names
    folders = ["core", "agents", "screens", "data", "scripts"]
    files = [*ROOT.glob("*.py"), *(f for d in folders for f in (ROOT / d).rglob("*.py"))]
    offenders = [str(f.relative_to(ROOT)) for f in files
                 if re.search(r"truth\.db|TRUTH_DB|user_truth|order_probability", f.read_text())]
    assert set(offenders) <= allowed
