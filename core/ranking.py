"""Taste matching and ranking. Plain rules, no ML.

`rank_by_taste` is the one function a trained model would replace later.
"""
import json
from datetime import timedelta

import pandas as pd

import config


def _taste_actions(conn, merchant_id: str, taste: str) -> pd.DataFrame:
    """Recent clicks and redemptions on a taste, across all merchants, by reachable users.

    Reachable means they gave consent and live where this merchant serves.
    """
    start = config.AS_OF_DATE - timedelta(days=config.MATCH_WINDOW_DAYS)
    return pd.read_sql(
        """SELECT i.user_id, i.ts, i.action
           FROM interactions i
           JOIN products p USING (product_id)
           JOIN users u USING (user_id)
           WHERE i.action != 'seen' AND i.ts >= ? AND i.ts < ? AND u.consent = 1
             AND EXISTS (SELECT 1 FROM json_each(p.taste_tags) WHERE value = ?)
             AND u.area IN (SELECT value FROM merchants m, json_each(m.served_areas)
                            WHERE m.merchant_id = ?)""",
        conn, params=(start.isoformat(), config.AS_OF_DATE.isoformat(), taste, merchant_id),
        parse_dates=["ts"])


def matched_actions(conn, merchant_id: str, taste: str) -> pd.DataFrame:
    """The actions of users who match the taste (enough clicks or redemptions)."""
    actions = _taste_actions(conn, merchant_id, taste)
    counts = actions["user_id"].value_counts()
    return actions[actions["user_id"].isin(counts[counts >= config.MATCH_MIN_ACTIONS].index)]


def _points(actions: pd.DataFrame) -> pd.Series:
    """What each action is worth: orders count more than clicks, and recent ones more than old ones."""
    age = (pd.Timestamp(config.AS_OF_DATE) - actions["ts"].dt.normalize()).dt.days
    return actions["action"].map(config.ACTION_WEIGHTS) * 0.5 ** (age / config.SCORE_HALF_LIFE_DAYS)


def reachable_count(conn, merchant_id: str) -> int:
    """Everyone who gave consent and lives where this merchant serves."""
    return conn.execute(
        """SELECT COUNT(*) FROM users WHERE consent = 1 AND area IN
           (SELECT value FROM merchants m, json_each(m.served_areas) WHERE m.merchant_id = ?)""",
        (merchant_id,)).fetchone()[0]


def rank_by_taste(actions: pd.DataFrame, weekday: str | None = None) -> pd.Series:
    """Score per user_id, best first. Recent actions and the campaign's weekday count for more."""
    points = _points(actions)
    if weekday:
        points = points.where(actions["ts"].dt.day_name() != weekday, points * config.WEEKDAY_BOOST)
    scores = points.groupby(actions["user_id"]).sum().rename("score").reset_index()
    return scores.sort_values(["score", "user_id"], ascending=[False, True]).set_index("user_id")["score"]


def best_time_window(actions: pd.DataFrame, open_time: str, close_time: str) -> str:
    """The busiest window of whole hours while the merchant is open, such as "17:00-20:00"."""
    by_hour = actions["ts"].dt.hour.value_counts()
    first = int(open_time[:2]) + (open_time[3:] != "00")
    last = int(close_time[:2]) + (close_time == "23:59")
    length = config.CAMPAIGN_HOURS
    starts = range(first, max(first, last - length) + 1)
    best = max(starts, key=lambda s: sum(by_hour.get(h, 0) for h in range(s, s + length)))
    return f"{best:02d}:00-{min(best + length, last):02d}:00"


def taste_sizes(conn, merchant_id: str, tastes: list[str]) -> dict[str, int]:
    """Matching users per taste, largest first."""
    sizes = {t: int(matched_actions(conn, merchant_id, t)["user_id"].nunique()) for t in tastes}
    return dict(sorted(sizes.items(), key=lambda kv: (-kv[1], kv[0])))


# --- Customer view: the same taste score, turned around to rank offers for one person ---
def customer_tastes(conn, user_id: str) -> pd.Series:
    """The tastes one customer matches (same rule as audiences), with scores, strongest first."""
    start = config.AS_OF_DATE - timedelta(days=config.MATCH_WINDOW_DAYS)
    actions = pd.read_sql(
        """SELECT t.value AS taste, i.ts, i.action
           FROM interactions i JOIN products p USING (product_id), json_each(p.taste_tags) t
           WHERE i.user_id = ? AND i.action != 'seen' AND i.ts >= ? AND i.ts < ?""",
        conn, params=(user_id, start.isoformat(), config.AS_OF_DATE.isoformat()), parse_dates=["ts"])
    if actions.empty:
        return pd.Series(dtype=float)
    counts = actions["taste"].value_counts()
    scores = _points(actions).groupby(actions["taste"]).sum()
    scores = scores[counts.reindex(scores.index) >= config.MATCH_MIN_ACTIONS]
    return scores.sort_index().sort_values(ascending=False, kind="stable")


def nearby_offers(conn, area: str) -> pd.DataFrame:
    """Every product sold in this area, most ordered by everyone first."""
    start = config.AS_OF_DATE - timedelta(days=config.MATCH_WINDOW_DAYS)
    df = pd.read_sql(
        """SELECT p.product_id, p.name, p.price, p.taste_tags, m.name AS merchant,
                  (SELECT COUNT(*) FROM interactions i WHERE i.product_id = p.product_id
                   AND i.action = 'redeemed' AND i.ts >= ? AND i.ts < ?) AS orders
           FROM products p JOIN merchants m USING (merchant_id)
           WHERE ? IN (SELECT value FROM json_each(m.served_areas))
           ORDER BY orders DESC, p.product_id""",
        conn, params=(start.isoformat(), config.AS_OF_DATE.isoformat(), area))
    df["taste_tags"] = df["taste_tags"].map(json.loads)
    return df


def rank_offers(offers: pd.DataFrame, tastes: pd.Series) -> pd.DataFrame:
    """Offers ordered by the customer's strongest matching taste. Popularity breaks ties.

    With no known tastes this is simply the popular list.
    """
    score = offers["taste_tags"].map(lambda tags: max(tastes.get(t, 0.0) for t in tags))
    return offers.assign(score=score).sort_values("score", ascending=False, kind="stable")


def sample_customers(conn, count: int) -> list[tuple[str, str]]:
    """(user_id, area) of consenting customers, evenly spaced through the list rather than hand-picked."""
    rows = conn.execute("SELECT user_id, area FROM users WHERE consent = 1 ORDER BY user_id").fetchall()
    gap = max(1, len(rows) // count)
    return [(r["user_id"], r["area"]) for r in rows[::gap][:count]]
