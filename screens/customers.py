import streamlit as st

import config
import ui
from core import campaigns, db, ranking

m = ui.require_pro("Customers")
ui.header("Customers", "Groups of people near you who agreed to receive offers, by what they like. "
          "We only ever show group totals.", "people")

with db.connect() as conn:
    products = db.get_products(conn, m.merchant_id)
    tastes = sorted({t for p in products for t in p.taste_tags})
    sizes = ranking.taste_sizes(conn, m.merchant_id, tastes)
shown = {t: n for t, n in sizes.items() if n >= config.MIN_AUDIENCE_SIZE}
if not shown:
    st.info("There are no groups large enough to show yet. We need at least 50 people to protect their privacy.")
    st.stop()


st.subheader("What people like")
st.caption("Choose a group to see when they are active. Someone can be in more than one group.")
state_key = f"group_{m.merchant_id}"
if st.session_state.get(state_key) not in shown:
    st.session_state[state_key] = next(iter(shown))
taste = st.session_state[state_key]
for column, (t, n) in zip(st.columns(max(4, len(shown))), shown.items()):
    with column, ui.card(f"lift_taste_{t}"):
        ui.taste_tile(t, n, max(shown.values()))
        if st.button("Selected" if t == taste else "Choose", key=f"choose_{t}", width="stretch",
                     type="primary" if t == taste else "secondary"):
            st.session_state[state_key] = t
            st.rerun()
if len(shown) < len(sizes):
    st.caption("Some groups are too small to show.")

with db.connect() as conn:
    actions = ranking.matched_actions(conn, m.merchant_id, taste)
best = ranking.best_time_window(actions, m.open_time, m.close_time)
by_day = actions["ts"].dt.day_name().value_counts().reindex(config.WEEKDAYS, fill_value=0)
by_hour = actions["ts"].dt.hour.value_counts()

st.subheader(f"When {campaigns.people(taste)} are active")
st.write(f"Busiest day: **{by_day.idxmax()}**. Busiest hours while you are open: "
         f"**{campaigns.format_hours(*best.split('-'))}**.")
days, hours = st.columns(2, gap="medium")
with days, ui.card("days"):
    st.caption("Clicks and orders by day")
    ui.bar_chart({d[:3]: int(n) for d, n in by_day.items()}, by_day.idxmax()[:3], "Clicks and orders")
with hours, ui.card("hours"):
    st.caption("Clicks and orders by time of day")
    blocks = {f"{h % 12 or 12}-{(h + 3) % 12 or 12} {'am' if h + 3 < 12 else 'pm'}": sum(int(by_hour.get(x, 0)) for x in range(h, h + 3))
              for h in range(8, 23, 3)}
    ui.bar_chart(blocks, max(blocks, key=blocks.get), "Clicks and orders")

if st.button(f"Start a campaign for {campaigns.people(taste)}", type="primary"):
    with db.connect() as conn:
        weekday = db.slowest_day(conn, m.merchant_id)
    audience = ui.saved_audience(m.merchant_id, taste, weekday)
    product = max((p for p in products if taste in p.taste_tags), key=lambda p: p.price * (1 - config.COMMISSION_RATE) - p.cost)
    begin, end = best.split("-")
    discount = min(15, m.max_discount_pct)
    draft = ui.make_draft(m.merchant_id, audience, product.product_id, discount, weekday, begin, end)
    if hasattr(draft, "error"):
        st.warning(ui.md(draft.error))
    else:
        ui.open_in_create(draft)
