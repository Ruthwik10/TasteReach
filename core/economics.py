"""Offer math. Every number a merchant sees comes from here, never from an LLM."""
import math

import config
from core.schemas import Merchant, OfferRow, Product


def interpolate(table: dict[float, float], discount_pct: float) -> float:
    """Straight line between known points. Refuses anything outside them."""
    points = sorted(table)
    if not points[0] <= discount_pct <= points[-1]:
        raise ValueError(f"Discount must be between {points[0]}% and {points[-1]}%.")
    for low, high in zip(points, points[1:]):
        if discount_pct <= high:
            share = (discount_pct - low) / (high - low)
            return table[low] + share * (table[high] - table[low])


def forecast(price: float, cost: float, discount_pct: float, audience_size: int) -> OfferRow:
    offer_price = price * (1 - discount_pct / 100)
    raw_orders = audience_size * interpolate(config.RESPONSE_RATES, discount_pct)
    orders = math.floor(round(raw_orders, 6) + 0.5)  # half rounds up, unlike Python's round()
    sales = orders * offer_price
    gross_profit = orders * (offer_price - cost)
    commission = sales * config.COMMISSION_RATE
    return OfferRow(
        discount_pct=discount_pct, offer_price=round(offer_price, 2), orders=orders,
        sales=round(sales, 2), gross_profit=round(gross_profit, 2), commission=round(commission, 2),
        net_profit=round(gross_profit - commission, 2),
        margin_pct=round((offer_price - cost) / offer_price * 100, 1))


def compare_discounts(merchant: Merchant, product: Product, audience_size: int,
                   discounts: list[float]) -> tuple[list[OfferRow], OfferRow | None]:
    """Forecast each discount and pick the allowed one with the highest net profit."""
    if min(discounts) > merchant.max_discount_pct:
        raise ValueError(f"{min(discounts):g}% is above your maximum discount of {merchant.max_discount_pct:g}%.")
    rows = []
    for discount in sorted(set(discounts)):
        row = forecast(product.price, product.cost, discount, audience_size)
        if discount > merchant.max_discount_pct:
            row.reason = f"{discount:g}% is above your maximum discount of {merchant.max_discount_pct:g}%."
        elif row.margin_pct < merchant.min_margin_pct:
            row.reason = (f"{discount:g}% leaves a {row.margin_pct:g}% margin, "
                          f"below your minimum of {merchant.min_margin_pct:g}%.")
        row.valid = row.reason is None
        rows.append(row)
    valid = [r for r in rows if r.valid]
    # On a tie, the smaller discount wins
    return rows, max(valid, key=lambda r: (r.net_profit, -r.discount_pct), default=None)
