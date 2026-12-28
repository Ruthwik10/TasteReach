import streamlit as st

import config
import ui
from core import campaigns, db, ranking

m = ui.merchant()
with db.connect() as conn:
    orders, sales = db.month_totals(conn, m.merchant_id)
    by_day = db.orders_by_weekday(conn, m.merchant_id)
    products = db.get_products(conn, m.merchant_id)
    if m.plan == "pro":
        tastes = sorted({t for p in products for t in p.taste_tags})
        taste, people = next(iter(ranking.taste_sizes(conn, m.merchant_id, tastes).items()))
        nearby = ranking.reachable_count(conn, m.merchant_id)
slowest = min(by_day, key=by_day.get)
live = sum(c["status"] == "approved" for c in campaigns.list_campaigns(m.merchant_id))

show_people = m.plan == "pro" and people >= config.MIN_AUDIENCE_SIZE
PROMISE = "Stop sending the same offer to everyone. Reach the people nearby who already like what you sell."
if show_people:
    ui.scene(m.name, PROMISE, m.category, people / nearby,
             f"{people:,} of {nearby:,} people nearby like {config.TASTE_LABELS[taste]}")
else:
    ui.scene(m.name, PROMISE, m.category, .4)

ui.kpis([("Orders this month", f"{orders:,}", "bag", "mint"), ("Sales this month", f"${sales:,.0f}", "money", "butter"),
         ("Slowest day", slowest, "calendar", "peach"), ("Live campaigns", str(live), "megaphone", "sky")])
st.caption("Sales count past orders at today's prices.")

others = [n for day, n in by_day.items() if day != slowest]
gap = 1 - by_day[slowest] / (sum(others) / len(others))
chart, suggestion = st.columns([1.35, 1], gap="medium")
with chart, ui.card("orders", height="stretch"):
    st.subheader("Orders by day")
    st.write(f"{slowest} brings **{gap:.0%} fewer orders** than your other days (last {config.HISTORY_DAYS} days).")
    ui.bar_chart({day[:3]: n for day, n in by_day.items()}, slowest[:3], "Orders", height=290)

with suggestion, ui.card("suggest", height="stretch"):
    if show_people:
        star = next(p for p in products if taste in p.taste_tags)
        st.html(ui.photo(star.product_id, star.name, "9.5rem", "Suggested"))
        st.subheader(f"Fill your quiet {slowest}s")
        st.write(f"About **{people:,} people** near you like {config.TASTE_LABELS[taste]}. "
                 "We can pick the best ones and prepare an offer for you to approve.")
        if st.button(f"Plan a {slowest} campaign", type="primary", icon=":material/auto_awesome:", width="stretch"):
            st.session_state.ask_next = f"{slowest}s are slow. Help me get more orders."
            st.switch_page("screens/ask.py")
    else:
        st.html(ui.photo(m.merchant_id, m.name, "9.5rem"))
        st.subheader(f"Fill your quiet {slowest}s")
        st.write(ui.md(f"{slowest} is your slowest day. On the Pro plan (${config.PRO_MONTHLY_FEE:g} a month), our "
                       "marketing team finds the right people and prepares an offer for you to approve."))

st.subheader("How it works")
ui.explain_steps("how", [
    ("heart", "We learn what people like", "From the offers they click and order, with their consent."),
    ("chat", "You ask in plain words", "\"Tuesdays are slow. Help me get more orders.\""),
    ("check", "You approve", "You see the expected orders and profit first. Nothing runs without your OK.")])
