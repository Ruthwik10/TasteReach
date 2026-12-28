import streamlit as st

import ui
from agents.graph import Session

EXAMPLES = ["Tuesdays are slow. Help me get more orders.", "Who likes my food?", "Is 25% off too much?"]

m = ui.require_pro("Ask")
ASSISTANT, MERCHANT = ":material/auto_awesome:", ":material/storefront:"

agents = st.session_state.setdefault("agents", {})
if m.merchant_id not in agents:
    agents[m.merchant_id] = {"session": Session(m.merchant_id), "chat": []}
session, chat = agents[m.merchant_id]["session"], agents[m.merchant_id]["chat"]


def say(role: str, text: str, steps: list[str] | None = None) -> None:
    chat.append({"role": role, "text": text, "steps": steps})


request = st.session_state.pop("ask_next", None)
if not chat and not request:
    ui.header("What would you like to improve?", "Tell us in your own words. We find the right people, test the offer "
              "and prepare a campaign for you to approve.", "robot")
    st.subheader("Try one of these")
    examples = EXAMPLES if m.category == "restaurant" else [EXAMPLES[0], "Who likes what I sell?", EXAMPLES[2]]
    ideas = [("calendar", "Fill a slow day"), ("people", "Know your customers"), ("label", "Check a discount")]
    for i, (column, example, (icon, title)) in enumerate(zip(st.columns(3), examples, ideas)):
        with column, ui.card(f"lift_idea_{i}", height="stretch"):
            st.html(f'<div class="step">{ui.icon(icon)}<h3>{title}</h3></div>')
            if st.button(example, width="stretch"):
                st.session_state.ask_next = example
                st.rerun()
else:
    ui.header("Ask", "Your marketing team is ready. Ask for a campaign, or change the one below.", "robot")

for message in chat:
    with st.chat_message(message["role"], avatar=ASSISTANT if message["role"] == "assistant" else MERCHANT):
        st.write(ui.md(message["text"]))
        if message["steps"]:
            with st.expander("How we got this"):
                ui.team_steps(message["steps"])

request = st.chat_input("Ask for a campaign, or change one: \"Make it 20% instead\"") or request
if request:
    with st.chat_message("user", avatar=MERCHANT):
        st.write(ui.md(request))
    with st.spinner("Your team is working on it. This can take up to a minute."):
        reply = session.send(request)
    say("user", request)
    say("assistant", reply.text, reply.steps)
    st.rerun()

if draft := session.draft:
    with ui.card("campaign"):
        ui.campaign_card(draft)
        ui.assumptions(draft.rows)
        approve, edit, reject, _ = st.columns([1, 1, 1, 3])
        if approve.button("Approve", type="primary", width="stretch"):
            try:
                session.approve()
                say("assistant", "Approved. You can see it in Campaigns.")
                st.session_state.toast = "Campaign approved"
                st.rerun()
            except ValueError as e:
                st.error(ui.md(str(e)))
        if edit.button("Edit", width="stretch"):
            session.close("edit")
            say("assistant", "Opened in Create campaign so you can edit it.")
            ui.open_in_create(draft)
        if reject.button("Reject", width="stretch"):
            session.close("reject")
            say("assistant", "Rejected. Nothing was saved. Tell us what you would like instead.")
            st.rerun()
    st.caption("You can also type a change, such as \"Make it 20% instead\".")
