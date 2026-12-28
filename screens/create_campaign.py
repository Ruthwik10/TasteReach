from datetime import date

import streamlit as st

import config
import ui
from agents import tools
from core import campaigns, db
from core.schemas import ToolError

m = ui.require_pro("Create campaign")
ui.header("Create campaign", "Choose an offer. The forecast updates as you change it.", "megaphone")

with db.connect() as conn:
    products = {p.product_id: p for p in db.get_products(conn, m.merchant_id)}
    slowest = db.slowest_day(conn, m.merchant_id)

prefill = st.session_state.pop("prefill", None)
version = st.session_state.get("create_version", 0)
if prefill:  # new widget keys, so the fields take the prefilled values
    version = st.session_state.create_version = version + 1
    st.session_state.create_start = prefill
start = st.session_state.get("create_start")
if start and start.product_id not in products:
    start = None  # prefilled for another merchant
key = f"{m.merchant_id}_{version}"

form, result = st.columns([1, 1.25], gap="medium")
with form, ui.card("form"):
    ids = list(products)
    product_id = st.selectbox("Product", ids, index=ids.index(start.product_id) if start else 0,
                              format_func=lambda p: f"{products[p].name} ({campaigns.money(products[p].price)})",
                              key=f"product_{key}")
    tastes = products[product_id].taste_tags
    taste = st.selectbox("Who to reach", tastes, index=tastes.index(start.taste) if start and start.taste in tastes else 0,
                         format_func=lambda t: campaigns.people(t).capitalize(), key=f"taste_{key}_{product_id}")
    low, high = config.DISCOUNTS_TO_TEST[0], config.DISCOUNTS_TO_TEST[-1]
    default = start.discount_pct if start else min(15, m.max_discount_pct)
    discount = st.slider("Discount", low, high, int(min(max(default, low), high)), format="%d%%", key=f"discount_{key}")
    day = config.WEEKDAYS[date.fromisoformat(start.run_date).weekday()] if start else slowest
    weekday = st.selectbox("Day", config.WEEKDAYS, index=config.WEEKDAYS.index(day), key=f"day_{key}",
                           format_func=lambda d: f"{campaigns.next_run_date(d):%A, %b} {campaigns.next_run_date(d).day}")

    audience = ui.saved_audience(m.merchant_id, taste, weekday)
    if isinstance(audience, ToolError):
        st.warning(audience.error)
        st.stop()
    first, last = int(m.open_time[:2]), 24 if m.close_time == "23:59" else int(m.close_time[:2])
    same_taste = start and start.taste == taste
    begin, end = (start.start_time, start.end_time) if same_taste else audience.best_time.split("-")
    hours = [f"{h:02d}:00" for h in range(first, last + 1)]
    begin, end = st.select_slider(
        "Time", hours, value=(begin, end), key=f"time_{key}_{taste}",
        format_func=lambda h: f"{int(h[:2]) % 12 or 12} {'am' if int(h[:2]) % 24 < 12 else 'pm'}")
    st.caption(f"These people are most active from {campaigns.format_hours(*audience.best_time.split('-'))}. "
               "The time does not change the forecast.")

with result, ui.card("campaign"):
    draft = ui.make_draft(m.merchant_id, audience, product_id, discount, weekday, begin, end)
    if isinstance(draft, ToolError):
        st.warning(ui.md(draft.error))
        st.write("Choose a smaller discount, or change your limits in My store.")
    elif begin == end:
        st.warning("Please choose an end time after the start time.")
    else:
        ui.campaign_card(draft, wide=False)
        approve, save, _ = st.columns([1, 1.3, 1])
        if approve.button("Approve", type="primary", width="stretch"):
            try:
                campaigns.save_campaign(m.merchant_id, draft, "approve")
                st.session_state.toast = "Campaign approved"
                st.session_state.pop("create_start", None)
                st.switch_page("screens/campaigns.py")
            except ValueError as e:
                st.error(ui.md(str(e)))
        if save.button("Save as draft", width="stretch"):
            ui.drafts().append(draft)
            st.session_state.toast = "Draft saved"
            st.switch_page("screens/campaigns.py")
    usual = tools.simulate_offer(m.merchant_id, product_id, audience.audience_id)
    if not isinstance(usual, ToolError):
        st.caption(f"Most profitable of the usual discounts: **{usual.best.discount_pct:g}%**")
        ui.assumptions(usual.rows)
