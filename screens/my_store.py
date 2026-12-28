import pandas as pd
import streamlit as st
from pydantic import ValidationError

import ui
from core import campaigns, db

m = ui.merchant()
ui.header("My store", "Your products, prices and limits. New offers always use the values you save here.", "store")
with db.connect() as conn:
    products = db.get_products(conn, m.merchant_id)

with ui.card("store"), st.form("store", border=False):
    st.subheader("Limits for every offer")
    a, b = st.columns(2)
    margin = a.number_input("Minimum margin (%)", 0.0, 95.0, m.min_margin_pct, 1.0, format="%.0f", key=f"margin_{m.merchant_id}",
                            help="The share of the price you keep after the cost of the product")
    maximum = b.number_input("Maximum discount (%)", 0.0, 100.0, m.max_discount_pct, 1.0, format="%.0f", key=f"max_{m.merchant_id}",
                             help="We never suggest a bigger discount than this")
    st.subheader("Products")
    table = pd.DataFrame([{"Photo": ui.image_url(f"{p.product_id}.jpg"), "Product": p.name, "Price": p.price, "Cost": p.cost} for p in products])
    edited = st.data_editor(
        table, hide_index=True, key=f"products_{m.merchant_id}", num_rows="fixed", row_height=64, height=64 * len(products) + 42, disabled=["Photo"],
        column_config={"Photo": st.column_config.ImageColumn(width="small"),
                       "Product": st.column_config.TextColumn(required=True),
                       "Price": st.column_config.NumberColumn(format="$%.2f", min_value=0.01, step=0.01, required=True),
                       "Cost": st.column_config.NumberColumn(format="$%.2f", min_value=0.0, step=0.01, required=True)})
    if st.form_submit_button("Save changes", type="primary"):
        problem = None
        edited = edited.drop(columns="Photo")
        for name, price, cost in edited.itertuples(index=False):
            if not str(name or "").strip():
                problem = "Every product needs a name."
            elif cost >= price:
                problem = f"{name}: the cost must be lower than the price ({campaigns.money(price)})."
        if problem:
            st.error(ui.md(problem))
        else:
            try:
                with db.connect() as conn:  # all or nothing
                    db.update_limits(conn, m.merchant_id, margin, maximum)
                    for p, (name, price, cost) in zip(products, edited.itertuples(index=False)):
                        db.update_product(conn, m.merchant_id, p.product_id, name.strip(), round(price, 2), round(cost, 2))
                st.session_state.toast = "Saved. New offers will use these values."
                st.rerun()
            except (ValidationError, ValueError):
                st.error("Some values are not valid. Please check them and try again.")
