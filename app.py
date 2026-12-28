"""Start the app with: streamlit run app.py"""
import json
import logging

import streamlit as st

import ui
from core import db
from data.generate_data import data_exists, write_databases

st.set_page_config(page_title="TasteReach", page_icon=":material/target:", layout="wide")

SCREENS = [("home", "Home", "home"), ("ask", "Ask", "chat"), ("create_campaign", "Create campaign", "add_circle"),
           ("customers", "Customers", "group"), ("campaigns", "Campaigns", "campaign"),
           ("my_store", "My store", "storefront"), ("proof", "Proof", "fact_check"), ("customer_view", "Customer view", "person_search")]

if not data_exists():
    st.title("Almost ready")
    st.write("There is no demo data yet. Create it to start.")
    if st.button("Create demo data", type="primary"):
        with st.spinner("Creating demo data..."):
            write_databases()
        st.rerun()
    st.stop()

st.logo(str(ui.PHOTOS / "logo.svg"), size="large", icon_image=str(ui.PHOTOS / "mark.svg"))
page = st.navigation([st.Page(f"screens/{file}.py", title=title, icon=f":material/{icon}:", default=file == "home")
                      for file, title, icon in SCREENS])

with db.connect() as conn:
    merchants = {m.merchant_id: m for m in db.list_merchants(conn)}
with st.sidebar:
    st.selectbox("Your business", list(merchants), format_func=lambda m: merchants[m].name, key="merchant_id",
                 help="Stands in for logging in")
    if merchants[st.session_state.merchant_id].plan == "pro":
        st.badge("Pro plan", color="orange")
    else:
        st.badge("Basic plan", color="gray")
    with st.popover("Reset demo data"):
        st.write("This removes all campaigns and changes, and starts again.")
        if st.button("Yes, reset everything"):
            with st.spinner("Resetting..."):
                write_databases()
            for key in ("drafts", "audiences", "agents", "prefill", "proof", "ask_next"):
                st.session_state.pop(key, None)
            st.rerun()

    with st.popover("Photo credits"):
        st.caption("Photos are for illustration. We cropped them and brightened one.")
        st.caption("3D icons: Fluent UI Emoji by Microsoft, MIT. 3D scene: three.js, MIT.")
        for c in json.loads((ui.PHOTOS / "credits.json").read_text()):
            st.caption(f"[{c['title']}]({c['page']}) by {c['author']}, {c['license']}")

ui.page_style()
st.markdown(":gray-badge[:material/science: Demo with synthetic data]")
if message := st.session_state.pop("toast", None):
    st.toast(message)
try:
    page.run()
except Exception:  # no stack traces on screen. Streamlit's own stop and rerun signals are not Exceptions.
    logging.exception("Page failed")
    st.error("Something went wrong on this screen. Please try again, or use Reset demo data in the sidebar.")
