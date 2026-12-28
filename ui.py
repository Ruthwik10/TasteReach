"""Pieces shared by the screens: photos, offer cards, the plan gate and small charts."""
import base64
import json
from functools import lru_cache
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

import config
from agents import tools
from agents.graph import template_reason
from core import campaigns, db
from core.schemas import AudienceResult, CampaignDraft, Merchant, ToolError

ACCENT, MUTED, INK = "#d6371a", "#c3cbdc", "#1a2138"
PHOTOS = config.ROOT / "static"

# Which product photo stands for each taste
TASTE_PHOTOS = {
    "spicy": "p_ramen_1", "comfort": "p_ramen_5", "healthy": "p_green_1", "seafood": "p_sushi_1",
    "vegetarian": "p_green_4", "sneakers": "p_threads_1", "streetwear": "p_threads_4", "vintage": "p_threads_6",
    "commute": "p_ride_1", "night_out": "p_ride_3", "travel": "p_ride_5",
}

TASTE_ICONS = {
    "spicy": "pepper", "comfort": "ramen", "healthy": "salad", "seafood": "shrimp", "vegetarian": "leaf", "sneakers": "shoe",
    "streetwear": "tshirt", "vintage": "jeans", "commute": "car", "night_out": "night", "travel": "plane",
}


@lru_cache(maxsize=None)
def image_url(name: str) -> str:
    """The picture itself as text, so it shows without a separate file server."""
    kind = "png" if name.endswith(".png") else "jpeg"
    return f"data:image/{kind};base64,{base64.b64encode((PHOTOS / name).read_bytes()).decode()}"


def page_style() -> None:
    st.html(f"<style>{(PHOTOS / 'style.css').read_text()}</style>")


def card(name: str, **options):
    """A white card with a soft shadow. Names that start with "lift" also tilt when pointed at."""
    return st.container(border=True, key=f"card_{name}", **options)


def icon(name: str, css: str = "") -> str:
    return f'<img src="{image_url(f'icons/{name}.png')}" class="{css}" alt="">'


def header(title: str, text: str, icon_name: str) -> None:
    """The colored band with a 3D icon at the top of a screen."""
    st.html(f'<div class="head"><div><h1>{escape(title)}</h1><p>{escape(text)}</p></div>{icon(icon_name)}</div>')


def kpis(items: list[tuple[str, str, str, str]]) -> None:
    """Key numbers as (label, value, icon, tint)."""
    st.html('<div class="kpis">' + "".join(
        f'<div class="kpi"><i class="{tint}">{icon(name)}</i><div><span>{escape(label)}</span><b>{escape(value)}</b></div></div>'
        for label, value, name, tint in items) + "</div>")


def explain_steps(name: str, items: list[tuple[str, str, str]]) -> None:
    """Cards side by side as (icon, title, text)."""
    for i, (column, (icon_name, title, text)) in enumerate(zip(st.columns(len(items)), items)):
        with column, card(f"lift_{name}_{i}", height="stretch"):
            st.html(f'<div class="step">{icon(icon_name)}<h3>{escape(title)}</h3><p>{escape(text)}</p></div>')


def team_steps(steps: list[str]) -> None:
    """What each agent did, with its icon."""
    icons = {"Manager": "robot", "Audience": "people", "Offer": "label"}
    rows = [(icons.get(s.split(":")[0], "sparkles"), s) for s in steps]
    st.html('<div class="team">' + "".join(f"<div>{icon(i)}<span>{escape(s)}</span></div>" for i, s in rows) + "</div>")


def scene(title: str, text: str, category: str, share: float, key: str = "") -> None:
    """The moving 3D banner. `share` is the part of the crowd that lights up and receives offers."""
    data = json.dumps({"title": title, "text": text, "category": category, "share": share, "key": key})
    html = (PHOTOS / "scene.html").read_text().replace("/*DATA*/", data.replace("<", "\\u003c"))
    html = html.replace("/*THREE*/", (PHOTOS / "three.txt").read_text())
    st.iframe(html, height=350)


def photo(photo_id: str, name: str, height: str, tag: str = "") -> str:
    """HTML for one photo. Shows the first letter of the name if there is no photo."""
    inside = (f'<img src="{image_url(f'{photo_id}.jpg')}" alt="{escape(name)}">' if (PHOTOS / f"{photo_id}.jpg").exists()
              else f'<div class="letter">{escape(name[:1])}</div>')
    label = f'<span class="off">{escape(tag)}</span>' if tag else ""
    return f'<div class="photo" style="height:{height}">{inside}{label}</div>'


def offer_row(photo_id: str, name: str, detail: str, chip: str = "") -> None:
    """A small photo with a name and one line of detail."""
    badge = f'<span class="chip">{escape(chip)}</span>' if chip else ""
    st.html(f'<div class="offer">{photo(photo_id, name, "6.2rem")}<div><h4>{escape(name)}</h4>'
            f'<p>{escape(detail)}</p>{badge}</div></div>')


def beside_photo(photo_id: str, name: str):
    """A photo on the left. Use the returned column for what goes next to it."""
    left, right = st.columns([1, 5], gap="medium", vertical_alignment="center")
    left.html(photo(photo_id, name, "9rem"))
    return right


def taste_tile(taste: str, people_count: int, largest: int) -> None:
    label = config.TASTE_LABELS[taste].capitalize()
    st.html(f'<div class="tile">{photo(TASTE_PHOTOS[taste], label, "9.5rem")}{icon(TASTE_ICONS[taste], "icon3d")}<h4>{label}</h4>'
            f'<b>{people_count:,}</b> <span>people</span>'
            f'<div class="bar"><i style="width:{people_count / largest:.0%}"></i></div></div>')


def md(text: str) -> str:
    """Stop Streamlit from reading dollar signs as math."""
    return text.replace("$", "\\$")


def merchant() -> Merchant:
    with db.connect() as conn:
        return db.get_merchant(conn, st.session_state.merchant_id)


def require_pro(feature: str) -> Merchant:
    m = merchant()
    if m.plan != "pro":
        scene("Reach the right people",
              "Stop sending the same offer to everyone. Reach the people who already like what you sell.", m.category, .4)
        st.header(f"{feature} is part of the Pro plan")
        explain_steps("pro", [
            ("target", "The right people", "We find nearby customers who like what you make."),
            ("label", "The right offer", "We test discounts and protect your profit."),
            ("clock", "The right time", "We pick the hours when they are most active.")])
        st.write(md(f"**${config.PRO_MONTHLY_FEE:g} a month** plus the same {config.COMMISSION_RATE:.0%} commission. "
                    "Your Basic plan still includes Home, Campaigns and My store."))
        st.stop()
    return m


def drafts() -> list[CampaignDraft]:
    """This merchant's drafts. Kept in memory only, never in the campaigns table."""
    return st.session_state.setdefault("drafts", {}).setdefault(st.session_state.merchant_id, [])


def open_in_create(draft: CampaignDraft) -> None:
    st.session_state.prefill = draft
    st.switch_page("screens/create_campaign.py")


def saved_audience(merchant_id: str, taste: str, weekday: str) -> AudienceResult | ToolError:
    """Build each audience once per visit, so moving the slider does not create new ones."""
    cache = st.session_state.setdefault("audiences", {})
    key = (merchant_id, taste, weekday)
    if key not in cache:
        found = tools.find_users_by_taste(merchant_id, taste)
        if isinstance(found, ToolError):
            return found
        ranked = tools.rank_users(merchant_id, found.audience_id, weekday)
        if isinstance(ranked, ToolError):
            return ranked
        found.selected = ranked.selected
        cache[key] = found
    return cache[key]


def make_draft(merchant_id: str, audience: AudienceResult, product_id: str, discount: float, weekday: str,
               start: str, end: str) -> CampaignDraft | ToolError:
    """A campaign built by hand, using the same functions as the agents."""
    offer = tools.simulate_offer(merchant_id, product_id, audience.audience_id, [discount])
    if isinstance(offer, ToolError):
        return offer
    draft = campaigns.build_draft(audience, offer, weekday)
    if f"{start}-{end}" == audience.best_time:
        draft.reason = template_reason(draft, weekday, tools.get_merchant_profile(merchant_id))
    draft.start_time, draft.end_time = start, end
    return draft


def discount_table(rows) -> None:
    st.table(
        [{"Discount": f"{r.discount_pct:g}%", "Customer pays": campaigns.money(r.offer_price), "Orders": r.orders,
          "Sales": campaigns.money(r.sales), "Our commission": campaigns.money(r.commission),
          "Your profit": campaigns.money(r.net_profit), "Allowed": "Yes" if r.valid else r.reason} for r in rows],
        hide_index=True, border="horizontal")


def campaign_card(draft: CampaignDraft, wide: bool = True) -> None:
    """What the merchant is about to approve. Buttons are added by each screen."""
    if wide:
        left, right = st.columns([1, 1.7], gap="medium", vertical_alignment="center")
        left.html(photo(draft.product_id, draft.product, "20rem", f"{draft.discount_pct:g}% off"))
        with right:
            _campaign_facts(draft)
    else:
        st.html(photo(draft.product_id, draft.product, "15rem", f"{draft.discount_pct:g}% off"))
        _campaign_facts(draft)


def _campaign_facts(draft: CampaignDraft) -> None:
    offer_price = next((r.offer_price for r in draft.rows if r.discount_pct == draft.discount_pct), None)
    st.subheader(f"{draft.discount_pct:g}% off {draft.product}")
    st.write(f"{campaigns.format_date(draft.run_date)}, {campaigns.format_hours(draft.start_time, draft.end_time)}, "
             f"to nearby {campaigns.people(draft.taste)}")
    if offer_price is not None:
        full = offer_price / (1 - draft.discount_pct / 100)
        st.html(f'<div class="price"><b>{campaigns.money(offer_price)}</b> <s>{campaigns.money(full)}</s></div>')
    a, b, c = st.columns(3)
    a.metric("People reached", f"{draft.audience_size:,}")
    b.metric("Expected orders", f"about {draft.expected_orders}")
    c.metric("Expected profit", campaigns.money(draft.expected_net_profit), help="After our 10% commission")
    if draft.reason:
        st.markdown(md(f"**Why this works:** {draft.reason}"))


def assumptions(rows) -> None:
    with st.expander("Discounts tested and assumptions"):
        discount_table(rows)
        rates = ", ".join(f"{r:.1%} at {d}% off".replace(".0%", "%") for d, r in config.RESPONSE_RATES.items())
        st.caption(f"**Assumed share of people who order:** {rates}. This is an assumption, not a measurement.")
        st.caption(config.CONTROL_GROUP_NOTE)


def bar_chart(data: dict, highlight: str | None, unit: str, sort=None, horizontal=False, height=230):
    """One-color bars with the value on each, and one bar highlighted."""
    df = pd.DataFrame({"label": list(data), "value": list(data.values())})
    category = dict(shorthand="label:N", sort=sort or list(data), title=None)
    value = dict(shorthand="value:Q", title=None, axis=None)
    color = alt.condition(alt.datum.label == highlight, alt.value(ACCENT), alt.value(MUTED))
    base = alt.Chart(df).encode(tooltip=[alt.Tooltip("label:N", title=" "), alt.Tooltip("value:Q", title=unit, format=",")])
    if horizontal:
        base = base.encode(y=alt.Y(**category, axis=alt.Axis(labelLimit=220, ticks=False, domain=False)), x=alt.X(**value))
        bars = base.mark_bar(size=20, cornerRadiusEnd=4).encode(color=color)
        text = base.mark_text(align="left", dx=6, color=INK, fontSize=15)
    else:
        base = base.encode(y=alt.Y(**value))
        base = base.encode(x=alt.X(**category, scale=alt.Scale(paddingInner=.22, paddingOuter=.05),
                                   axis=alt.Axis(labelAngle=0, ticks=False, domain=False, labelOverlap=False)))
        bars = base.mark_bar(cornerRadiusEnd=6).encode(color=color)
        text = base.mark_text(dy=-9, color=INK, fontSize=15)
    chart = (bars + text.encode(text=alt.Text("value:Q", format=","))).properties(height=height, background="transparent")
    st.altair_chart(chart.configure_axis(labelFontSize=15, labelColor=INK, grid=False).configure_view(strokeWidth=0))
