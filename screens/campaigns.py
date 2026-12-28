import json
from datetime import date

import streamlit as st

import config
import ui
from core import campaigns
from core.schemas import AudienceResult, ToolError

COLORS = {"approved": "green", "paused": "orange", "cancelled": "gray"}
EVENTS = {"campaign_approved": "Campaign approved", "campaign_paused": "Campaign paused",
          "campaign_resumed": "Campaign resumed", "campaign_cancelled": "Campaign cancelled",
          "product_updated": "Product updated", "limits_updated": "Limits updated"}

m = ui.merchant()
ui.header("Campaigns", "Drafts to approve, campaigns that are live, and everything that happened.", "megaphone")


def run(action) -> None:
    try:
        action()
        st.rerun()
    except ValueError as e:
        st.error(ui.md(str(e)))


def duplicate(c: dict) -> None:
    """A copy for the next such weekday, with a fresh forecast. It needs its own approval."""
    audience = AudienceResult(audience_id=c["audience_id"], taste=c["taste"], matched=0,
                              best_time=f"{c['start_time']}-{c['end_time']}", selected=c["audience_size"])
    weekday = config.WEEKDAYS[date.fromisoformat(c["run_date"]).weekday()]
    draft = ui.make_draft(m.merchant_id, audience, c["product_id"], c["discount_pct"], weekday,
                          c["start_time"], c["end_time"])
    if isinstance(draft, ToolError):
        raise ValueError(draft.error)
    ui.drafts().append(draft)
    st.session_state.toast = "Copied to a new draft"


drafts, saved = ui.drafts(), campaigns.list_campaigns(m.merchant_id)
agents = st.session_state.get("agents", {}).get(m.merchant_id)
if agents and agents["session"].draft:
    with ui.card("waiting", horizontal=True, vertical_alignment="center"):
        st.write("A campaign is waiting for your answer in Ask.")
        st.page_link("screens/ask.py", label="Open Ask", icon=":material/chat:")

if not drafts and not saved:
    st.info("No campaigns yet. Your drafts and approved campaigns will appear here.")
    if m.plan == "pro":
        st.page_link("screens/create_campaign.py", label="Create a campaign", icon=":material/add_circle:")

if drafts:
    st.subheader("Drafts")
    st.caption("Drafts are lost when the app restarts.")
    for i, draft in enumerate(drafts):
        with ui.card(f"draft_{i}"), ui.beside_photo(draft.product_id, draft.product):
            st.markdown(f"#### {draft.discount_pct:g}% off {draft.product} :gray-badge[Draft]")
            st.write(ui.md(campaigns.describe(draft)))
            with st.container(horizontal=True):
                if st.button("Approve", type="primary", key=f"approve_{i}"):
                    def approve():
                        campaigns.save_campaign(m.merchant_id, draft, "approve")
                        drafts.pop(i)
                        st.session_state.toast = "Campaign approved"
                    run(approve)
                if m.plan == "pro" and st.button("Edit", key=f"edit_{i}"):
                    drafts.pop(i)
                    ui.open_in_create(draft)
                if st.button("Delete draft", key=f"delete_{i}"):
                    run(lambda: drafts.pop(i))

if saved:
    st.subheader("Your campaigns")
for c in saved:
    cid, status = c["campaign_id"], c["status"]
    with ui.card(f"saved_{c['campaign_id']}"), ui.beside_photo(c["product_id"], c["product"]):
        st.markdown(f"#### {c['discount_pct']:g}% off {c['product']} :{COLORS[status]}-badge[{status.capitalize()}]")
        st.write(ui.md(f"{campaigns.format_date(c['run_date'])}, {campaigns.format_hours(c['start_time'], c['end_time'])}, "
                       f"to {c['audience_size']:,} {campaigns.people(c['taste'])}. Expected: about {c['expected_orders']} "
                       f"orders and {campaigns.money(c['expected_net_profit'])} profit."))
        with st.container(horizontal=True):
            if status == "approved" and st.button("Pause", key=f"pause_{cid}"):
                run(lambda: campaigns.change_status(m.merchant_id, cid, "pause"))
            if status == "paused" and st.button("Resume", type="primary", key=f"resume_{cid}"):
                run(lambda: campaigns.change_status(m.merchant_id, cid, "resume"))
            if status != "cancelled" and st.button("Cancel campaign", key=f"cancel_{cid}"):
                run(lambda: campaigns.change_status(m.merchant_id, cid, "cancel"))
            if st.button("Duplicate", key=f"duplicate_{cid}"):
                run(lambda: duplicate(c))

if log := campaigns.list_actions(m.merchant_id):
    st.subheader("History")

    def details(row: dict) -> str:
        d = json.loads(row["details_json"])
        if "product" in d:
            return f"{d['product']}: price {campaigns.money(d['price'])}, cost {campaigns.money(d['cost'])}"
        if "min_margin_pct" in d:
            return f"Minimum margin {d['min_margin_pct']:g}%, maximum discount {d['max_discount_pct']:g}%"
        product = next((c for c in saved if c["campaign_id"] == d["campaign"]), None)
        return f"{product['discount_pct']:g}% off {product['product']}" if product else ""

    st.table([{"When": f"{campaigns.format_date(r['ts'])}, {r['ts'][11:16]}", "What": EVENTS[r["action"]],
                   "Details": details(r)} for r in log], hide_index=True, border="horizontal")
