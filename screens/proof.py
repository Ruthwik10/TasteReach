import altair as alt
import pandas as pd
import streamlit as st

import config
import ui
from core import campaigns, db
from core.evaluation import NOTE, SIMULATIONS, evaluate

m = ui.merchant()
ui.header("Is our analysis right?", "When we made the demo data, we hid the true answers in a separate file. "
          "The agents never see it. Here we compare what we found with those answers.", "magnifier")
st.info(NOTE, icon=":material/info:")

with db.connect() as conn:
    tastes = sorted({t for p in db.get_products(conn, m.merchant_id) for t in p.taste_tags})
    slowest = db.slowest_day(conn, m.merchant_id)
a, b, c, d = st.columns([1.9, 1.3, 1.1, 1.35], vertical_alignment="bottom")
taste = a.selectbox("Audience", tastes, index=tastes.index("spicy") if "spicy" in tastes else 0,
                    format_func=lambda t: campaigns.people(t).capitalize(), key=f"proof_taste_{m.merchant_id}")
weekday = b.selectbox("Day", config.WEEKDAYS, index=config.WEEKDAYS.index(slowest), key=f"proof_day_{m.merchant_id}")
discount = c.selectbox("Discount", config.DISCOUNTS_TO_TEST, index=2, format_func=lambda x: f"{x}%")
chosen = (m.merchant_id, taste, weekday, discount)
if d.button("Run the check", type="primary", width="stretch"):
    try:
        with st.spinner("Checking against the hidden answers..."):
            st.session_state.proof = (chosen, evaluate(*chosen))
    except ValueError as e:
        st.session_state.pop("proof", None)
        st.warning(str(e))
if st.session_state.get("proof", (None,))[0] != chosen:
    st.write("Choose a campaign to test, then select **Run the check**.")
    st.stop()
e = st.session_state.proof[1]
liked = config.TASTE_LABELS[taste]

st.subheader("1. Did we find the right people?")
x, y = st.columns(2)
x.metric(f"Our {e.selected} people who truly like {liked}", f"{e.precision:.0%}", help="Also called precision", border=True)
y.metric(f"Random {e.selected} people who truly like {liked}", f"{e.random_share:.0%}", border=True)

st.subheader("2. Did we find the right patterns?")


def plain(p, value: str) -> str:
    if p.name == "Best time window":
        return campaigns.format_hours(*value.split("-"))
    return config.TASTE_LABELS.get(value, value).capitalize() if p.name == "Top taste" else value


st.table([{"Pattern": p.name, "Planted": plain(p, p.planted), "Found": plain(p, p.found),
               "Result": {True: "✅ Pass", False: "❌ Fail", None: "Not planted"}[p.passed]} for p in e.patterns],
             hide_index=True, border="horizontal")
if e.patterns[-1].passed is False:
    st.write("**Why the group size is off:** we only count people with at least 2 clicks or orders in 60 days. "
             "Some true fans click less than that, so we miss them. A few others click without being true fans, "
             "so we count them by mistake. We left this result as it came out.")

st.subheader("3. Does targeting get more orders?")
ours, _, chance = e.groups
if chance.mean_orders:
    st.write(f"With the same {discount}% offer, our audience orders **{ours.mean_orders / chance.mean_orders:.1f} times** "
             f"as much as a random group. We forecast {e.forecast_orders} orders; the average was {ours.mean_orders:.1f}.")
df = pd.DataFrame([g.model_dump() for g in e.groups])
df["label"] = df["mean_orders"].map("average {:.1f}".format)
tips = [alt.Tooltip("group:N", title="Group"), alt.Tooltip("mean_orders:Q", title="Average orders", format=".1f"),
        alt.Tooltip("low:Q", title="95% of runs: from", format=".0f"), alt.Tooltip("high:Q", title="to", format=".0f")]
base = alt.Chart(df).encode(y=alt.Y("group:N", sort=None, title=None, axis=alt.Axis(ticks=False, domain=False, labelLimit=200)),
                            tooltip=tips)
bars = base.mark_bar(size=34, cornerRadiusEnd=8).encode(
    x=alt.X("mean_orders:Q", title="Orders", scale=alt.Scale(domainMin=0, domainMax=float(df["high"].max()) * 1.1)),
    color=alt.condition(alt.datum.group == "Our audience", alt.value(ui.ACCENT), alt.value(ui.MUTED)))
ranges = base.mark_rule(color=ui.INK, strokeWidth=2).encode(x="low:Q", x2="high:Q")
values = base.mark_text(align="left", dx=8, color=ui.INK, fontSize=16).encode(x="high:Q", text="label:N")
line_data = alt.Chart(pd.DataFrame({"x": [e.forecast_orders], "t": [f"Our forecast: {e.forecast_orders}"]}))
line = line_data.mark_rule(color=ui.INK, strokeDash=[5, 4], strokeWidth=1.5).encode(x="x:Q")
line_label = line_data.mark_text(align="left", dx=6, color=ui.INK, fontSize=15).encode(x="x:Q", y=alt.value(-10), text="t:N")
with ui.card("proof_chart"):
    st.altair_chart((bars + ranges + line + values + line_label).properties(background="transparent", height=270, padding={"top": 24})
                .configure_axis(labelFontSize=16, titleFontSize=15, labelColor=ui.INK, gridColor="#e8ebf0")
                .configure_view(strokeWidth=0))
st.caption(f"Average orders over {SIMULATIONS} simulated runs. The dark line on each bar is the range that covers 95% of runs.")
with st.expander("See the numbers"):
    st.table([{"Group": g.group, "Truly like it": f"{g.fan_share:.0%}", "Average orders": f"{g.mean_orders:.1f}",
                   "95% of runs": f"{g.low:.0f} to {g.high:.0f}"} for g in e.groups], hide_index=True)
