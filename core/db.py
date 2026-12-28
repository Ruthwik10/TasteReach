"""SQLite access for poc.db. This module knows nothing about the answer key."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import config
from core.schemas import Merchant, Product

# List columns (served_areas, taste_tags) are stored as JSON text.
SCHEMA = """
CREATE TABLE users (
    user_id TEXT PRIMARY KEY, area TEXT NOT NULL, consent INTEGER NOT NULL
);
CREATE TABLE merchants (
    merchant_id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
    area TEXT NOT NULL, served_areas TEXT NOT NULL,
    open_time TEXT NOT NULL, close_time TEXT NOT NULL, plan TEXT NOT NULL,
    min_margin_pct REAL NOT NULL, max_discount_pct REAL NOT NULL
);
CREATE TABLE products (
    product_id TEXT PRIMARY KEY, merchant_id TEXT NOT NULL REFERENCES merchants,
    name TEXT NOT NULL, product_type TEXT NOT NULL, taste_tags TEXT NOT NULL,
    price REAL NOT NULL, cost REAL NOT NULL
);
CREATE TABLE interactions (
    interaction_id INTEGER PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users,
    product_id TEXT NOT NULL REFERENCES products, ts TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('seen', 'clicked', 'redeemed')),
    device TEXT NOT NULL
);
CREATE INDEX idx_interactions_product ON interactions (product_id, ts);
CREATE INDEX idx_interactions_user ON interactions (user_id, ts);

CREATE TABLE audiences (
    audience_id TEXT PRIMARY KEY, merchant_id TEXT NOT NULL REFERENCES merchants,
    taste TEXT NOT NULL, matched_count INTEGER NOT NULL,
    selected_count INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE audience_members (
    audience_id TEXT NOT NULL REFERENCES audiences, user_id TEXT NOT NULL REFERENCES users,
    score REAL NOT NULL, selected INTEGER NOT NULL,
    PRIMARY KEY (audience_id, user_id)
);
CREATE TABLE campaigns (
    campaign_id TEXT PRIMARY KEY, merchant_id TEXT NOT NULL REFERENCES merchants,
    audience_id TEXT NOT NULL REFERENCES audiences,
    product_id TEXT NOT NULL REFERENCES products, discount_pct REAL NOT NULL,
    run_date TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
    expected_orders INTEGER NOT NULL, expected_net_profit REAL NOT NULL,
    status TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE action_log (
    log_id INTEGER PRIMARY KEY, merchant_id TEXT NOT NULL REFERENCES merchants,
    ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, details_json TEXT NOT NULL
);
"""


@contextmanager
def connect(path: Path | None = None):
    """Open the database, commit on success, roll back on error, always close."""
    path = Path(path or config.POC_DB)
    if not path.exists():
        raise FileNotFoundError("No demo data yet. Run: python -m data.generate_data")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def get_merchant(conn, merchant_id: str) -> Merchant:
    row = conn.execute("SELECT * FROM merchants WHERE merchant_id = ?", (merchant_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown merchant.")
    return Merchant(**{**dict(row), "served_areas": json.loads(row["served_areas"])})


def list_merchants(conn) -> list[Merchant]:
    ids = conn.execute("SELECT merchant_id FROM merchants ORDER BY rowid").fetchall()
    return [get_merchant(conn, r["merchant_id"]) for r in ids]


def get_products(conn, merchant_id: str) -> list[Product]:
    rows = conn.execute("SELECT * FROM products WHERE merchant_id = ? ORDER BY rowid", (merchant_id,))
    return [Product(**{**dict(r), "taste_tags": json.loads(r["taste_tags"])}) for r in rows]


def get_product(conn, merchant_id: str, product_id: str) -> Product | None:
    """None if the product does not exist or belongs to another merchant."""
    return next((p for p in get_products(conn, merchant_id) if p.product_id == product_id), None)


def orders_by_weekday(conn, merchant_id: str) -> dict[str, int]:
    rows = conn.execute(
        """SELECT CAST(strftime('%w', i.ts) AS INTEGER) AS dow, COUNT(*) AS n
           FROM interactions i JOIN products p USING (product_id)
           WHERE p.merchant_id = ? AND i.action = 'redeemed' GROUP BY dow""", (merchant_id,))
    counts = {r["dow"]: r["n"] for r in rows}  # SQLite counts from Sunday = 0
    return {day: counts.get((i + 1) % 7, 0) for i, day in enumerate(config.WEEKDAYS)}


def slowest_day(conn, merchant_id: str) -> str:
    by_day = orders_by_weekday(conn, merchant_id)
    return min(by_day, key=by_day.get)


def month_totals(conn, merchant_id: str) -> tuple[int, float]:
    """Orders and sales so far this month. Past orders are valued at today's menu price."""
    row = conn.execute(
        """SELECT COUNT(*) AS n, COALESCE(SUM(p.price), 0) AS sales
           FROM interactions i JOIN products p USING (product_id)
           WHERE p.merchant_id = ? AND i.action = 'redeemed' AND i.ts >= ?""",
        (merchant_id, config.AS_OF_DATE.replace(day=1).isoformat())).fetchone()
    return row["n"], round(row["sales"], 2)


def update_product(conn, merchant_id: str, product_id: str, name: str, price: float, cost: float) -> None:
    """Pydantic rejects bad values before anything is saved."""
    old = get_product(conn, merchant_id, product_id)
    if old is None:
        raise ValueError("That product is not in your store.")
    new = Product(**{**old.model_dump(), "name": name, "price": price, "cost": cost})
    if new != old:
        conn.execute("UPDATE products SET name = ?, price = ?, cost = ? WHERE product_id = ? AND merchant_id = ?",
                     (new.name, new.price, new.cost, product_id, merchant_id))
        log_action(conn, merchant_id, "merchant", "product_updated",
                   {"product": new.name, "price": new.price, "cost": new.cost})


def update_limits(conn, merchant_id: str, min_margin_pct: float, max_discount_pct: float) -> None:
    old = get_merchant(conn, merchant_id)
    new = Merchant(**{**old.model_dump(), "min_margin_pct": min_margin_pct, "max_discount_pct": max_discount_pct})
    if new != old:
        conn.execute("UPDATE merchants SET min_margin_pct = ?, max_discount_pct = ? WHERE merchant_id = ?",
                     (new.min_margin_pct, new.max_discount_pct, merchant_id))
        log_action(conn, merchant_id, "merchant", "limits_updated",
                   {"min_margin_pct": min_margin_pct, "max_discount_pct": max_discount_pct})


def log_action(conn, merchant_id: str, actor: str, action: str, details: dict) -> None:
    conn.execute(
        "INSERT INTO action_log (merchant_id, ts, actor, action, details_json) VALUES (?, ?, ?, ?, ?)",
        (merchant_id, datetime.now().isoformat(" ", "seconds"), actor, action, json.dumps(details)))
