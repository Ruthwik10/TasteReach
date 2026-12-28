"""Everything we say to the LLM. Only totals and menu data go in, never user_ids."""
import json

from langchain_core.messages import HumanMessage, SystemMessage

import config
from core.schemas import CampaignDraft, MenuItem, MerchantProfile, Task

TASK = """You are the manager of a small marketing team that helps one merchant sell more.
Turn the merchant's message into JSON with exactly these keys:
- goal: one of
  "more_orders": they want more sales or a new campaign
  "who_likes": they ask who their customers are or who likes their products
  "check_discount": they ask whether a discount is good, too much or too little
  "change_campaign": they want to change the campaign they already have
  "unrelated": anything else, including questions about other merchants
- weekday: the full English day name, such as "Tuesday", or null
- taste: one of {tastes}, or null
- product: one of {products}, or null
- discount_pct: the percentage as a number, such as 20, or null
Use null for anything the merchant did not say. Do not guess.
Reply with only the JSON object."""

AUDIENCE = """You are the audience agent. Choose the taste group this merchant should reach.
Unless the merchant asked for a taste or product, choose the largest group.
Always answer by calling the find_users_by_taste tool once."""

OFFER = """You are the offer agent. Choose one product to promote to the audience, then test discounts on it.
The product must have the audience's taste in its taste_tags.
Unless the merchant asked for a product, choose the one with the highest profit_per_order.
Always answer by calling the simulate_offer tool once."""

REASON = """You explain a marketing campaign to a shop owner with no technical knowledge.
Write one short, friendly sentence on why this campaign makes sense for them.
Do not use any numbers, and do not mention agents, data or models. Reply with only the sentence."""

HELP = ("I can help you get more orders, find out who likes what you sell, and check or change an offer. "
        "Try: \"Tuesdays are slow. Help me get more orders.\"")


def task_messages(request: str, menu: list[MenuItem], has_campaign: bool) -> list:
    system = TASK.format(tastes=json.dumps(sorted({t for i in menu for t in i.taste_tags})),
                         products=json.dumps([i.name for i in menu]))
    status = "They already have a campaign." if has_campaign else "They have no campaign yet."
    return [SystemMessage(system), HumanMessage(f"{status}\nMerchant's message: {request}")]


def audience_messages(request: str, task: Task, sizes: dict[str, int]) -> list:
    return [SystemMessage(AUDIENCE), HumanMessage(
        f"Merchant's message: {request}\nWhat they want: {task.model_dump_json(exclude_none=True)}\n"
        f"People nearby per taste: {json.dumps(sizes)}")]


def offer_messages(request: str, audience_id: str, taste: str, size: int, menu: list[MenuItem],
                   discounts: list[float]) -> list:
    items = [{"product_id": i.product_id, "name": i.name, "taste_tags": i.taste_tags, "price": i.price,
              "profit_per_order": round(i.price * (1 - config.COMMISSION_RATE) - i.cost, 2)} for i in menu]
    return [SystemMessage(OFFER), HumanMessage(
        f"Merchant's message: {request}\nAudience: {audience_id}, {size} people who like {taste}\n"
        f"Discounts to test: {json.dumps(discounts)}\nMenu: {json.dumps(items)}")]


def reason_messages(draft: CampaignDraft, weekday: str, profile: MerchantProfile) -> list:
    slow = "their slowest day" if weekday == profile.slowest_day else "a day they chose"
    return [SystemMessage(REASON), HumanMessage(
        f"Merchant: {profile.name} ({profile.category})\nCampaign: a discount on {draft.product}\n"
        f"Day: {weekday}, {slow}\nTime: when these people are most active\n"
        f"Audience: nearby people who like {config.TASTE_LABELS.get(draft.taste, draft.taste)}\n"
        f"The discount was the most profitable of those tested and allowed.")]
