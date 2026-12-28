"""The agent tools. Plain functions first; `llm_tools` wraps them for the agents.

`merchant_id` always comes from the session. It is not in any schema the LLM sees.
No tool returns a user_id.
"""
from datetime import datetime

from langchain_core.tools import StructuredTool
from langgraph.types import interrupt
from pydantic import BaseModel, Field

import config
from core import db, ranking
from core.economics import compare_discounts
from core.schemas import (AudienceResult, CampaignDraft, Menu, MenuItem, MerchantProfile, OfferResult,
                          RankResult, ToolError, Weekday)

TOO_SMALL = ToolError(error="Audience too small. We need a larger group to protect people's privacy.")


# --- Input schemas (what the LLM may set) ---
class NoInput(BaseModel):
    pass


class FindUsersInput(BaseModel):
    taste: str = Field(description="One taste tag from the merchant's menu, such as 'spicy'")


class RankUsersInput(BaseModel):
    audience_id: str
    weekday: Weekday | None = None
    limit: int = Field(default=config.DEFAULT_AUDIENCE_LIMIT, ge=1, le=5000)


class SimulateOfferInput(BaseModel):
    product_id: str = Field(description="A product_id from the menu")
    audience_id: str = Field(description="The saved audience, such as 'aud_001'")
    discounts: list[float] = Field(default=config.DISCOUNTS_TO_TEST, min_length=1, max_length=10,
                                   description="Discount percentages to test, such as [5, 10, 15, 20, 25]")


# --- Manager tools ---
def get_merchant_profile(merchant_id: str) -> MerchantProfile:
    with db.connect() as conn:
        m = db.get_merchant(conn, merchant_id)
        return MerchantProfile(**m.model_dump(include=set(MerchantProfile.model_fields)),
                               orders_by_weekday=db.orders_by_weekday(conn, merchant_id),
                               slowest_day=db.slowest_day(conn, merchant_id))


def request_approval(draft: CampaignDraft) -> dict:
    """Pause the graph until the merchant answers with approve, edit or reject."""
    return interrupt(draft.model_dump())


# --- Audience tools ---
def _get_audience(conn, merchant_id: str, audience_id: str):
    return conn.execute("SELECT * FROM audiences WHERE audience_id = ? AND merchant_id = ?",
                        (audience_id, merchant_id)).fetchone()


def find_users_by_taste(merchant_id: str, taste: str) -> AudienceResult | ToolError:
    taste = taste.strip().lower()
    with db.connect() as conn:
        merchant = db.get_merchant(conn, merchant_id)
        tastes = sorted({t for p in db.get_products(conn, merchant_id) for t in p.taste_tags})
        if taste not in tastes:
            return ToolError(error=f"Nothing in your store matches that taste. Choose one of: {', '.join(tastes)}.")
        actions = ranking.matched_actions(conn, merchant_id, taste)
        scores = ranking.rank_by_taste(actions)
        if len(scores) < config.MIN_AUDIENCE_SIZE:
            return TOO_SMALL
        number = conn.execute("SELECT COUNT(*) FROM audiences").fetchone()[0] + 1
        audience_id = f"aud_{number:03d}"
        conn.execute("INSERT INTO audiences VALUES (?, ?, ?, ?, 0, ?)",
                     (audience_id, merchant_id, taste, len(scores), datetime.now().isoformat(" ", "seconds")))
        conn.executemany("INSERT INTO audience_members VALUES (?, ?, ?, 0)",
                         [(audience_id, user_id, score) for user_id, score in scores.items()])
        return AudienceResult(
            audience_id=audience_id, taste=taste, matched=len(scores),
            best_time=ranking.best_time_window(actions, merchant.open_time, merchant.close_time))


def rank_users(merchant_id: str, audience_id: str, weekday: str | None = None,
               limit: int = config.DEFAULT_AUDIENCE_LIMIT) -> RankResult | ToolError:
    if weekday is not None and weekday not in config.WEEKDAYS:
        return ToolError(error="Please give a day of the week, such as Tuesday.")
    if limit < config.MIN_AUDIENCE_SIZE:
        return TOO_SMALL
    with db.connect() as conn:
        audience = _get_audience(conn, merchant_id, audience_id)
        if audience is None:
            return ToolError(error="We could not find that audience.")
        scores = ranking.rank_by_taste(ranking.matched_actions(conn, merchant_id, audience["taste"]), weekday)
        conn.executemany(
            "UPDATE audience_members SET score = ?, selected = ? WHERE audience_id = ? AND user_id = ?",
            [(score, int(i < limit), audience_id, user_id) for i, (user_id, score) in enumerate(scores.items())])
        selected = min(limit, len(scores))
        conn.execute("UPDATE audiences SET selected_count = ? WHERE audience_id = ?", (selected, audience_id))
        return RankResult(audience_id=audience_id, selected=selected)


# --- Offer tools ---
def get_menu(merchant_id: str) -> Menu:
    with db.connect() as conn:
        return Menu(items=[MenuItem(**p.model_dump(include=set(MenuItem.model_fields)))
                           for p in db.get_products(conn, merchant_id)])


def simulate_offer(merchant_id: str, product_id: str, audience_id: str,
                   discounts: list[float] | None = None) -> OfferResult | ToolError:
    with db.connect() as conn:
        merchant = db.get_merchant(conn, merchant_id)
        product = db.get_product(conn, merchant_id, product_id)
        audience = _get_audience(conn, merchant_id, audience_id)
    if product is None:
        return ToolError(error="That product is not in your store.")
    if audience is None:
        return ToolError(error="We could not find that audience.")
    size = audience["selected_count"]
    if size < config.MIN_AUDIENCE_SIZE:
        return TOO_SMALL
    try:
        rows, best = compare_discounts(merchant, product, size, discounts or config.DISCOUNTS_TO_TEST)
    except ValueError as e:
        return ToolError(error=str(e))
    if best is None:
        return ToolError(error=" ".join(r.reason for r in rows))
    return OfferResult(product_id=product_id, product=product.name, audience_id=audience_id,
                       audience_size=size, rows=rows, best=best)


def llm_tools(merchant_id: str) -> dict[str, StructuredTool]:
    """The tools an LLM can call, with merchant_id already filled in by code."""
    def wrap(func, schema, description):
        def call(**kwargs):
            return func(merchant_id, **kwargs)
        return StructuredTool.from_function(call, name=func.__name__, description=description, args_schema=schema)

    tools = [
        wrap(get_merchant_profile, NoInput, "The merchant's name, hours, limits and orders by weekday."),
        wrap(find_users_by_taste, FindUsersInput, "Find and save the group of nearby people who like a taste."),
        wrap(rank_users, RankUsersInput, "Pick the best people in a saved audience for a weekday."),
        wrap(get_menu, NoInput, "The merchant's products with prices, costs and taste tags."),
        wrap(simulate_offer, SimulateOfferInput, "Forecast orders and profit for a product at several discounts."),
    ]
    return {t.name: t for t in tools}
