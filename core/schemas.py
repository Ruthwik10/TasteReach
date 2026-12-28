"""Pydantic models shared across the app."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Merchant(BaseModel):
    merchant_id: str
    name: str
    category: Literal["restaurant", "fashion", "rides"]
    area: str
    served_areas: list[str] = Field(min_length=1)
    open_time: str = Field(pattern=r"^\d\d:\d\d$")
    close_time: str = Field(pattern=r"^\d\d:\d\d$")
    plan: Literal["basic", "pro"]
    min_margin_pct: float = Field(ge=0, lt=100)
    max_discount_pct: float = Field(ge=0, le=100)


class Product(BaseModel):
    product_id: str
    merchant_id: str
    name: str
    product_type: str
    taste_tags: list[str] = Field(min_length=1)
    price: float = Field(gt=0)
    cost: float = Field(ge=0)

    @model_validator(mode="after")
    def cost_below_price(self):
        if self.cost >= self.price:
            raise ValueError("cost must be below price")
        return self


Weekday = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class ToolError(BaseModel):
    """Returned instead of crashing. `error` is safe to show to a merchant."""
    error: str


class MerchantProfile(BaseModel):
    name: str
    category: str
    open_time: str
    close_time: str
    served_areas: list[str]
    min_margin_pct: float
    max_discount_pct: float
    orders_by_weekday: dict[str, int]
    slowest_day: str


class AudienceResult(BaseModel):
    audience_id: str
    taste: str
    matched: int
    best_time: str  # "17:00-20:00"
    selected: int = 0


class RankResult(BaseModel):
    audience_id: str
    selected: int


class MenuItem(BaseModel):
    product_id: str
    name: str
    price: float
    cost: float
    taste_tags: list[str]


class Menu(BaseModel):
    items: list[MenuItem]


class OfferRow(BaseModel):
    discount_pct: float
    offer_price: float
    orders: int
    sales: float
    gross_profit: float
    commission: float
    net_profit: float
    margin_pct: float
    valid: bool = True
    reason: str | None = None  # why this option is not allowed


class OfferResult(BaseModel):
    product_id: str
    product: str
    audience_id: str
    audience_size: int
    rows: list[OfferRow]
    best: OfferRow


class CampaignDraft(BaseModel):
    audience_id: str
    taste: str
    audience_size: int
    product_id: str
    product: str
    discount_pct: float
    run_date: str
    start_time: str
    end_time: str
    expected_orders: int
    expected_net_profit: float
    rows: list[OfferRow]
    reason: str = ""


class Task(BaseModel):
    """What the merchant asked for, as understood by the Manager."""
    goal: Literal["more_orders", "who_likes", "check_discount", "change_campaign", "unrelated"]
    weekday: Weekday | None = None
    taste: str | None = None
    product: str | None = None
    discount_pct: float | None = Field(default=None, gt=0, le=100)
