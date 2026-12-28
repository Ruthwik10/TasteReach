"""Check our analysis against the hidden answer key.

This is the only code allowed to read truth.db. It returns totals only, never user_ids.
Run with: python -m core.evaluation
"""
import json
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd
from pydantic import BaseModel

import config
from core import db, ranking
from core.economics import forecast, interpolate

SIMULATIONS = 500
SIZE_TOLERANCE = 0.10

# Planted by the generator but not stored per user, so written down here.
PLANTED_SLOWEST_DAY = {"m_ramen": "Tuesday"}
PLANTED_HOURS = {"weekday_evening": (17, 20), "weekday_lunch": (11, 14), "weekend": (10, 18), "late_night": (20, 23)}

NOTE = (
    "This uses synthetic data. It shows that our method finds the patterns we planted. "
    "It does not prove the same results with real customers. That needs a pilot with a control group."
)


class PatternCheck(BaseModel):
    name: str
    planted: str
    found: str
    passed: bool | None  # None: nothing was planted to compare with


class GroupOrders(BaseModel):
    group: str
    fan_share: float
    mean_orders: float
    low: float   # the range that covers 95% of runs
    high: float


class Evaluation(BaseModel):
    taste: str
    selected: int
    precision: float
    random_share: float
    patterns: list[PatternCheck]
    groups: list[GroupOrders]
    forecast_orders: int


def _load_truth() -> tuple[pd.DataFrame, dict[int, dict[float, float]]]:
    if not config.TRUTH_DB.exists():
        raise FileNotFoundError("No answer key yet. Run: python -m data.generate_data")
    with closing(sqlite3.connect(config.TRUTH_DB)) as conn:
        truth = pd.read_sql("SELECT * FROM user_truth", conn, index_col="user_id")
        probabilities = pd.read_sql("SELECT * FROM order_probability", conn)
    truth["true_tastes"] = truth["true_tastes"].map(json.loads)
    tables = {int(likes): dict(zip(g["discount_pct"], g["probability"]))
              for likes, g in probabilities.groupby("likes_taste")}
    return truth, tables


def _reachable_activity(conn, merchant_id: str) -> pd.Series:
    """Every consenting user in the served areas, with how many interactions they had. Most active first."""
    df = pd.read_sql(
        """SELECT u.user_id, COUNT(i.interaction_id) AS n
           FROM users u LEFT JOIN interactions i USING (user_id)
           WHERE u.consent = 1 AND u.area IN (SELECT value FROM merchants m, json_each(m.served_areas)
                                              WHERE m.merchant_id = ?)
           GROUP BY u.user_id ORDER BY n DESC, u.user_id""", conn, params=(merchant_id,))
    return df.set_index("user_id")["n"]


def evaluate(merchant_id: str, taste: str, weekday: str, discount_pct: float,
             limit: int = config.DEFAULT_AUDIENCE_LIMIT) -> Evaluation:
    # What our method finds, using only poc.db
    with db.connect() as conn:
        merchant = db.get_merchant(conn, merchant_id)
        tastes = sorted({t for p in db.get_products(conn, merchant_id) for t in p.taste_tags})
        actions = ranking.matched_actions(conn, merchant_id, taste)
        selected = ranking.rank_by_taste(actions, weekday).index[:limit]
        if len(selected) < config.MIN_AUDIENCE_SIZE:
            raise ValueError("Audience too small to check.")
        found_day = db.slowest_day(conn, merchant_id)
        found_top = next(iter(ranking.taste_sizes(conn, merchant_id, tastes)))
        activity = _reachable_activity(conn, merchant_id)
    found_time = ranking.best_time_window(actions, merchant.open_time, merchant.close_time)
    found_size = actions["user_id"].nunique()

    # The hidden answers
    truth, probabilities = _load_truth()
    reachable = truth.loc[activity.index]
    is_fan = reachable["true_tastes"].map(lambda ts: taste in ts)
    n = len(selected)
    rng = np.random.default_rng(config.SEED)
    groups = {
        "Our audience": selected,
        "Most active users": activity.index[:n],
        "Random users": rng.choice(activity.index.to_numpy(), size=n, replace=False),
    }

    # Patterns
    true_sizes = {t: int(reachable["true_tastes"].map(lambda ts: t in ts).sum()) for t in tastes}
    true_top = max(true_sizes, key=true_sizes.get)
    true_size = true_sizes[taste]
    start, end = PLANTED_HOURS[reachable.loc[is_fan, "preferred_time"].mode()[0]]
    found_start, found_end = (int(t[:2]) for t in found_time.split("-"))
    planted_day = PLANTED_SLOWEST_DAY.get(merchant_id)
    patterns = [
        PatternCheck(name="Slowest day", planted=planted_day or "Nothing planted", found=found_day,
                     passed=found_day == planted_day if planted_day else None),
        PatternCheck(name="Best time window", planted=f"{start}:00-{end}:00", found=found_time,
                     passed=start <= found_start and found_end <= end),
        PatternCheck(name="Top taste", planted=true_top, found=found_top, passed=found_top == true_top),
        PatternCheck(name="Size of taste group", planted=f"{true_size:,}",
                     found=f"{found_size:,} ({found_size / true_size - 1:+.1%})",
                     passed=abs(found_size - true_size) <= SIZE_TOLERANCE * true_size),
    ]

    # Simulated orders
    p_fan, p_other = (interpolate(probabilities[k], discount_pct) for k in (1, 0))
    results = []
    for name, members in groups.items():
        fans = int(is_fan.loc[members].sum())
        orders = rng.binomial(fans, p_fan, SIMULATIONS) + rng.binomial(n - fans, p_other, SIMULATIONS)
        low, high = np.percentile(orders, [2.5, 97.5])
        results.append(GroupOrders(group=name, fan_share=fans / n, mean_orders=float(orders.mean()),
                                   low=float(low), high=float(high)))
    return Evaluation(taste=taste, selected=n, precision=results[0].fan_share, random_share=results[2].fan_share,
                      patterns=patterns, groups=results,
                      forecast_orders=forecast(1, 0, discount_pct, n).orders)


if __name__ == "__main__":
    e = evaluate("m_ramen", "spicy", "Tuesday", 15)
    print("1. Did we find the right people?")
    print(f"   {e.precision:.1%} of our {e.selected} truly like {e.taste}; random group: {e.random_share:.1%}")
    print("2. Did we find the right patterns?")
    for c in e.patterns:
        status = {True: "PASS", False: "FAIL", None: "n/a"}[c.passed]
        print(f"   {status}  {c.name:<20} planted {c.planted:<14} found {c.found}")
    print("3. Does targeting get more orders?")
    for g in e.groups:
        print(f"   {g.group:<18} {g.mean_orders:5.1f} orders  (95% of runs: {g.low:.0f} to {g.high:.0f})")
    print(f"   Our forecast       {e.forecast_orders:5d} orders")
    print("\n" + NOTE)
