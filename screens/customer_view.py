import streamlit as st

import config
import ui
from core import campaigns, db, ranking

ui.header("Customer view", "What one customer would see. On the left, what everyone orders most. On the right, "
          "the same offers ordered by what this customer likes.", "phone")
st.caption("For demos only, not for merchants. It shows every business that serves the customer's area, "
           "whichever business is selected in the sidebar.")

with db.connect() as conn:
    customers = ranking.sample_customers(conn, config.SAMPLE_CUSTOMERS)
    # The options are plain numbers, so no user_id ever reaches the browser
    number = st.selectbox("Choose a customer", range(len(customers)),
                          format_func=lambda i: f"Customer {i + 1} ({customers[i][1]})")
    user_id, area = customers[number]
    tastes = ranking.customer_tastes(conn, user_id)
    popular = ranking.nearby_offers(conn, area)
ranked = ranking.rank_offers(popular, tastes)

if tastes.empty:
    st.info("We do not know this customer's taste yet, because they rarely click. They see the popular offers.")
else:
    names = [config.TASTE_LABELS[t] for t in tastes.index]
    st.write(f"From their clicks and orders, this customer likes: **{', '.join(names)}**"
             + (" (strongest first)." if len(names) > 1 else "."))


def fits(tags: list[str]) -> bool:
    return any(t in tastes.index for t in tags)


def show(title: str, offers) -> None:
    top = offers.head(config.OFFERS_SHOWN)
    st.subheader(title)
    if not tastes.empty:
        st.write(f"**{int(top['taste_tags'].map(fits).sum())} of {len(top)}** match this customer's taste")
    for place, offer in enumerate(top.itertuples(), 1):
        with ui.card(f"lift_offer_{title[:4]}_{place}"):
            ui.offer_row(offer.product_id, f"{place}. {offer.name}", f"{offer.merchant}, {campaigns.money(offer.price)}",
                         "Matches their taste" if fits(offer.taste_tags) else "")


left, right = st.columns(2, gap="large")
with left:
    show("Most popular offers", popular)
with right:
    show("Ranked by their taste", ranked)
