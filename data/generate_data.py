"""Create the synthetic demo data: poc.db and the hidden answer key truth.db.

Run with: python -m data.generate_data

Each user first gets a true taste, then clicks are created from it, with noise.
FROZEN after Phase 1: do not tune these settings to improve a Proof result.
"""
import json
import os
import random
import sqlite3
from datetime import datetime, time, timedelta
from pathlib import Path

import config
from core.db import SCHEMA
from core.schemas import Merchant, Product

N_USERS = 5_000
MEAN_EVENTS_PER_USER = 21.5
CONSENT_RATE = 0.85

AREAS = ["Riverside", "Old Town", "Harbor", "Midtown", "Hillcrest", "Eastgate", "Northfield", "Lakeside"]

# (id, name, category, area, served areas, open, close, plan, min margin %, max discount %)
MERCHANTS = [
    ("m_ramen", "Ramen House", "restaurant", "Midtown",
     ["Midtown", "Old Town", "Riverside", "Harbor", "Eastgate"], "11:00", "22:00", "pro", 40, 25),
    ("m_taco", "Taco Corner", "restaurant", "Hillcrest",
     ["Hillcrest", "Midtown", "Northfield", "Lakeside", "Eastgate"], "11:00", "23:00", "pro", 35, 25),
    ("m_green", "Green Bowl", "restaurant", "Old Town",
     ["Old Town", "Midtown", "Riverside", "Hillcrest"], "10:00", "20:00", "basic", 40, 20),
    ("m_sushi", "Sushi Lane", "restaurant", "Harbor",
     ["Harbor", "Old Town", "Lakeside", "Northfield", "Eastgate"], "12:00", "22:00", "pro", 45, 20),
    ("m_threads", "Street Threads", "fashion", "Eastgate", AREAS, "10:00", "20:00", "pro", 35, 25),
    ("m_ride", "CityRide", "rides", "Midtown", AREAS, "00:00", "23:59", "basic", 15, 20),
]

# merchant id -> (name, type, taste tags, price, cost)
PRODUCTS = {
    "m_ramen": [
        ("Spicy Ramen", "main", ["spicy"], 16.00, 6.00),
        ("Fire Miso Ramen", "main", ["spicy", "comfort"], 17.00, 7.00),
        ("Chili Garlic Dumplings", "side", ["spicy"], 9.00, 3.50),
        ("Classic Shoyu Ramen", "main", ["comfort"], 15.00, 5.50),
        ("Tonkotsu Ramen", "main", ["comfort"], 17.00, 7.00),
        ("Veggie Ramen", "main", ["vegetarian"], 14.00, 5.00),
        ("Seaweed Salad", "side", ["healthy"], 7.00, 2.50),
    ],
    "m_taco": [
        ("Hot Habanero Tacos", "main", ["spicy"], 12.00, 4.50),
        ("Chipotle Chicken Burrito", "main", ["spicy", "comfort"], 13.00, 5.00),
        ("Jalapeno Nachos", "side", ["spicy"], 9.00, 3.00),
        ("Beef Quesadilla", "main", ["comfort"], 11.00, 4.50),
        ("Baja Fish Tacos", "main", ["seafood"], 13.50, 5.50),
        ("Black Bean Tacos", "main", ["vegetarian"], 10.50, 3.50),
        ("Churros", "dessert", ["comfort"], 6.00, 1.80),
    ],
    "m_green": [
        ("Harvest Bowl", "main", ["healthy", "vegetarian"], 13.00, 5.00),
        ("Protein Power Bowl", "main", ["healthy"], 15.00, 6.50),
        ("Kale Caesar", "main", ["healthy"], 12.00, 4.50),
        ("Falafel Bowl", "main", ["vegetarian"], 13.00, 4.80),
        ("Green Smoothie", "drink", ["healthy"], 8.00, 2.80),
        ("Lentil Soup", "side", ["vegetarian", "comfort"], 7.50, 2.20),
        ("Salmon Greens Bowl", "main", ["healthy", "seafood"], 16.50, 7.50),
    ],
    "m_sushi": [
        ("Salmon Nigiri Set", "main", ["seafood"], 19.00, 8.50),
        ("Spicy Tuna Roll", "main", ["spicy", "seafood"], 14.00, 6.00),
        ("Rainbow Roll", "main", ["seafood"], 17.00, 7.50),
        ("Avocado Roll", "main", ["vegetarian"], 9.00, 3.00),
        ("Sashimi Plate", "main", ["seafood", "healthy"], 24.00, 11.00),
        ("Shrimp Tempura", "side", ["seafood", "comfort"], 13.00, 5.50),
        ("Edamame", "side", ["vegetarian", "healthy"], 6.00, 1.50),
    ],
    "m_threads": [
        ("Court Classic Sneakers", "shoes", ["sneakers"], 95.00, 45.00),
        ("Runner X Sneakers", "shoes", ["sneakers"], 120.00, 58.00),
        ("High-Top Sneakers", "shoes", ["sneakers"], 110.00, 52.00),
        ("Graphic Hoodie", "clothing", ["streetwear"], 65.00, 26.00),
        ("Cargo Pants", "clothing", ["streetwear"], 72.00, 30.00),
        ("Retro Denim Jacket", "clothing", ["vintage"], 98.00, 44.00),
        ("Vintage Band Tee", "clothing", ["vintage"], 38.00, 13.00),
    ],
    "m_ride": [
        ("Commuter Pass", "pass", ["commute"], 45.00, 33.00),
        ("Rush Hour Ride", "ride", ["commute"], 14.00, 10.50),
        ("Night Out Ride", "ride", ["night_out"], 18.00, 13.50),
        ("Airport Transfer", "ride", ["travel"], 42.00, 31.00),
        ("Weekend Day Trip", "ride", ["travel"], 60.00, 45.00),
    ],
}

# How likely each taste is to be a user's main taste. Half of users get a second one.
TASTE_WEIGHTS = {
    "spicy": 43, "comfort": 11, "healthy": 11, "seafood": 9, "vegetarian": 7, "sneakers": 9,
    "streetwear": 5, "vintage": 3, "commute": 6, "night_out": 3, "travel": 2,
}
SECOND_TASTE_RATE = 0.5

# When users browse. (weekend?, start hour, end hour)
TIME_WINDOWS = {
    "weekday_evening": (False, 17, 20),
    "weekday_lunch": (False, 11, 14),
    "weekend": (True, 10, 18),
    "late_night": (None, 20, 23),
}
TIME_WEIGHTS = {"weekday_evening": 25, "weekday_lunch": 30, "weekend": 28, "late_night": 17}
SPICY_EVENING_RATE = 0.85
IN_PREFERRED_TIME_RATE = 0.8

# Noise
QUIET_RATE, QUIET_ACTIVITY = 0.12, 0.25      # users, fans included, who barely click
CURIOUS_RATE, CURIOUS_NOISE = 0.10, 0.50     # users who often look at things they do not like
NORMAL_NOISE = 0.15

ACTIONS = ["seen", "clicked", "redeemed"]
LIKED_ACTION_WEIGHTS = [48, 42, 10]
NOISE_ACTION_WEIGHTS = [70, 27, 3]

# Orders happen all week (Mon..Sun), unlike browsing.
ORDER_DAY_WEIGHTS = [1.0, 1.0, 1.0, 1.05, 1.25, 1.3, 1.1]
RAMEN_TUESDAY_WEIGHT = 0.45

# Street Threads: click on sneakers a lot, never buy them.
N_SNEAKER_BROWSERS = 160
SNEAKER_BROWSER_EXTRA_CLICKS = (5, 10)

# Chance that a user really orders, by discount %. Differs on purpose from config.RESPONSE_RATES.
ORDER_PROBABILITY = {
    True: {5: 0.025, 10: 0.045, 15: 0.07, 20: 0.075, 25: 0.08},
    False: {5: 0.003, 10: 0.006, 15: 0.01, 20: 0.011, 25: 0.012},
}


def _pick(rng, weights: dict):
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def _random_time(rng, start_min: int, end_min: int) -> time:
    second = rng.randrange(start_min * 60, end_min * 60)
    return time(second // 3600, second // 60 % 60, second % 60)


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def generate(seed: int = config.SEED) -> dict[str, list[tuple]]:
    """Build every table in memory. The same seed always gives the same rows."""
    rng = random.Random(seed)
    merchants = [Merchant(**dict(zip(Merchant.model_fields, row))) for row in MERCHANTS]
    products = [
        Product(product_id=f"{m.merchant_id.replace('m_', 'p_')}_{i}", merchant_id=m.merchant_id,
                name=name, product_type=kind, taste_tags=tags, price=price, cost=cost)
        for m in merchants
        for i, (name, kind, tags, price, cost) in enumerate(PRODUCTS[m.merchant_id], 1)
    ]
    merchant_by_id = {m.merchant_id: m for m in merchants}
    sneakers = [p for p in products if "sneakers" in p.taste_tags]

    days = [config.AS_OF_DATE - timedelta(days=n) for n in range(config.HISTORY_DAYS, 0, -1)]
    weekdays = [d for d in days if d.weekday() < 5]
    weekends = [d for d in days if d.weekday() >= 5]
    order_weights = [ORDER_DAY_WEIGHTS[d.weekday()] for d in days]
    ramen_order_weights = [
        RAMEN_TUESDAY_WEIGHT if d.weekday() == 1 else ORDER_DAY_WEIGHTS[d.weekday()] for d in days
    ]

    def browse_time(preferred: str) -> datetime:
        if rng.random() < IN_PREFERRED_TIME_RATE:
            weekend, start, end = TIME_WINDOWS[preferred]
            day = rng.choice(days if weekend is None else weekends if weekend else weekdays)
            return datetime.combine(day, _random_time(rng, start * 60, end * 60))
        return datetime.combine(rng.choice(days), _random_time(rng, 8 * 60, 23 * 60))

    def order_time(merchant: Merchant) -> datetime:
        weights = ramen_order_weights if merchant.merchant_id == "m_ramen" else order_weights
        day = rng.choices(days, weights=weights)[0]
        start, end = _minutes(merchant.open_time), _minutes(merchant.close_time)
        if rng.random() < 0.5:  # half of orders are around dinner time
            start, end = max(start, 17 * 60), min(end, 21 * 60)
        return datetime.combine(day, _random_time(rng, start, end))

    # Users and their true tastes
    users, truth = [], []
    for n in range(1, N_USERS + 1):
        tastes = [_pick(rng, TASTE_WEIGHTS)]
        if rng.random() < SECOND_TASTE_RATE:
            tastes.append(_pick(rng, {t: w for t, w in TASTE_WEIGHTS.items() if t != tastes[0]}))
        if "spicy" in tastes and rng.random() < SPICY_EVENING_RATE:
            preferred = "weekday_evening"
        else:
            preferred = _pick(rng, TIME_WEIGHTS)
        user_id = f"u_{n:05d}"
        users.append((user_id, rng.choice(AREAS), int(rng.random() < CONSENT_RATE)))
        truth.append((user_id, tastes, preferred))

    sneaker_fans = [user_id for user_id, tastes, _ in truth if "sneakers" in tastes]
    sneaker_browsers = set(rng.sample(sneaker_fans, N_SNEAKER_BROWSERS))

    # Interactions, created from the true tastes plus noise
    events = []
    for (user_id, area, _), (_, tastes, preferred) in zip(users, truth):
        nearby = [p for p in products if area in merchant_by_id[p.merchant_id].served_areas]
        liked = {t: [p for p in nearby if t in p.taste_tags] for t in tastes}
        noise = CURIOUS_NOISE if rng.random() < CURIOUS_RATE else NORMAL_NOISE
        activity = rng.gammavariate(2.5, MEAN_EVENTS_PER_USER / 2.5)
        if rng.random() < QUIET_RATE:
            activity *= QUIET_ACTIVITY
        device = rng.choices(["ios", "android", "web"], weights=[45, 40, 15])[0]
        is_sneaker_browser = user_id in sneaker_browsers

        for _ in range(max(1, round(activity))):
            options = liked[rng.choice(tastes)]
            if options and rng.random() >= noise:
                product, action_weights = rng.choice(options), LIKED_ACTION_WEIGHTS
            else:
                product, action_weights = rng.choice(nearby), NOISE_ACTION_WEIGHTS
            action = rng.choices(ACTIONS, weights=action_weights)[0]
            if is_sneaker_browser and action == "redeemed" and "sneakers" in product.taste_tags:
                action = "clicked"
            if action == "redeemed":
                ts = order_time(merchant_by_id[product.merchant_id])
            else:
                ts = browse_time(preferred)
            events.append((ts.isoformat(sep=" "), user_id, product.product_id, action, device))

        if is_sneaker_browser:
            for _ in range(rng.randint(*SNEAKER_BROWSER_EXTRA_CLICKS)):
                ts = browse_time(preferred).isoformat(sep=" ")
                events.append((ts, user_id, rng.choice(sneakers).product_id, "clicked", device))

    events.sort()
    return {
        "users": users,
        "merchants": [tuple(json.dumps(v) if isinstance(v, list) else v
                            for v in m.model_dump().values()) for m in merchants],
        "products": [tuple(json.dumps(v) if isinstance(v, list) else v
                           for v in p.model_dump().values()) for p in products],
        "interactions": [(i, user_id, product_id, ts, action, device)
                         for i, (ts, user_id, product_id, action, device) in enumerate(events, 1)],
        "user_truth": [(user_id, json.dumps(tastes), preferred) for user_id, tastes, preferred in truth],
        "order_probability": [(int(likes), discount, p)
                              for likes, row in ORDER_PROBABILITY.items() for discount, p in row.items()],
    }


TRUTH_SCHEMA = """
CREATE TABLE user_truth (
    user_id TEXT PRIMARY KEY, true_tastes TEXT NOT NULL, preferred_time TEXT NOT NULL
);
CREATE TABLE order_probability (
    likes_taste INTEGER NOT NULL, discount_pct INTEGER NOT NULL, probability REAL NOT NULL,
    PRIMARY KEY (likes_taste, discount_pct)
);
"""


def _write_db(path: Path, schema: str, tables: dict[str, list[tuple]]) -> None:
    """Build in a temporary file, then swap it in, so a failed run never leaves half a database."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    try:
        with conn:
            conn.executescript(schema)
            for name, rows in tables.items():
                marks = ", ".join("?" * len(rows[0]))
                conn.executemany(f"INSERT INTO {name} VALUES ({marks})", rows)
    finally:
        conn.close()
    os.replace(tmp, path)


def data_exists() -> bool:
    return config.POC_DB.exists() and config.TRUTH_DB.exists()


def write_databases(poc_path: Path | None = None, truth_path: Path | None = None) -> dict[str, int]:
    """Create both databases from scratch. Returns the row count of each poc.db table."""
    poc_path, truth_path = poc_path or config.POC_DB, truth_path or config.TRUTH_DB
    tables = generate()
    truth = {name: tables.pop(name) for name in ("user_truth", "order_probability")}
    _write_db(Path(poc_path), SCHEMA, tables)
    _write_db(Path(truth_path), TRUTH_SCHEMA, truth)
    return {name: len(rows) for name, rows in tables.items()}


if __name__ == "__main__":
    for table, count in write_databases().items():
        print(f"{table:<13}{count:>8,} rows")
    print(f"Saved {config.POC_DB.name} and {config.TRUTH_DB.name} in {config.POC_DB.parent}")
