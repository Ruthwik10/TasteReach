"""Phase 1: the planted patterns are visible in poc.db alone, and data is reproducible."""
import json
from datetime import timedelta

import pandas as pd
import pytest

import config
from core.db import connect
from data.generate_data import generate, write_databases


@pytest.fixture(scope="module")
def events(poc_db):
    """Every interaction joined to its user and product."""
    with connect(poc_db) as conn:
        df = pd.read_sql(
            """SELECT i.*, u.area, u.consent, p.merchant_id, p.taste_tags
               FROM interactions i JOIN users u USING (user_id) JOIN products p USING (product_id)""",
            conn, parse_dates=["ts"])
    df["taste_tags"] = df["taste_tags"].map(json.loads)
    return df


@pytest.fixture(scope="module")
def merchants(poc_db):
    with connect(poc_db) as conn:
        df = pd.read_sql("SELECT * FROM merchants", conn).set_index("name")
    df["served_areas"] = df["served_areas"].map(json.loads)
    return df


def has_tag(events, tag):
    return events[events["taste_tags"].map(lambda tags: tag in tags)]


@pytest.fixture(scope="module")
def spicy_clicks(events, merchants):
    """Spicy clicks and redemptions by the users who match the section 6 rule for Ramen House."""
    start = pd.Timestamp(config.AS_OF_DATE - timedelta(days=config.MATCH_WINDOW_DAYS))
    df = has_tag(events, "spicy")
    df = df[(df["ts"] >= start) & (df["action"] != "seen") & (df["consent"] == 1)
            & df["area"].isin(merchants.loc["Ramen House", "served_areas"])]
    counts = df["user_id"].value_counts()
    return df[df["user_id"].isin(counts[counts >= config.MATCH_MIN_ACTIONS].index)]


def test_table_sizes(poc_db, events, merchants):
    with connect(poc_db) as conn:
        users = pd.read_sql("SELECT * FROM users", conn)
        n_products = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    assert len(users) == 5_000
    assert 0.83 <= users["consent"].mean() <= 0.87
    assert len(merchants) == 6
    assert n_products == 40
    assert 95_000 <= len(events) <= 105_000
    assert events["ts"].min() >= pd.Timestamp(config.AS_OF_DATE - timedelta(days=90))
    assert events["ts"].max() < pd.Timestamp(config.AS_OF_DATE)


def test_pattern_1_ramen_house_is_clearly_slowest_on_tuesday(events):
    orders = events[(events["merchant_id"] == "m_ramen") & (events["action"] == "redeemed")]
    by_day = orders["ts"].dt.day_name().value_counts()
    assert by_day["Tuesday"] <= 0.75 * by_day.drop("Tuesday").min()


def test_pattern_2_about_1200_users_match_spicy(spicy_clicks):
    assert 1_100 <= spicy_clicks["user_id"].nunique() <= 1_300


def test_pattern_3_spicy_users_click_mostly_on_weekday_evenings(spicy_clicks):
    ts = spicy_clicks.loc[spicy_clicks["action"] == "clicked", "ts"]
    evening = (ts.dt.day_of_week < 5) & ts.dt.hour.between(17, 19)
    assert evening.mean() > 0.5


def test_pattern_4_spicy_ramen(poc_db):
    with connect(poc_db) as conn:
        row = conn.execute("SELECT * FROM products WHERE name = 'Spicy Ramen'").fetchone()
    assert (row["merchant_id"], row["price"], row["cost"]) == ("m_ramen", 16.0, 6.0)
    assert json.loads(row["taste_tags"]) == ["spicy"]


def test_pattern_5_ramen_house_limits(merchants):
    ramen = merchants.loc["Ramen House"]
    assert (ramen["min_margin_pct"], ramen["max_discount_pct"]) == (40, 25)


def test_pattern_6_sneaker_browsers_who_never_buy(events):
    actions = has_tag(events, "sneakers").groupby(["user_id", "action"]).size().unstack(fill_value=0)
    group = actions[(actions["clicked"] >= 5) & (actions["redeemed"] == 0)]
    assert len(group) >= 150


def test_orders_only_happen_during_opening_hours(events, merchants):
    orders = events[events["action"] == "redeemed"].merge(merchants, on="merchant_id")
    clock = orders["ts"].dt.strftime("%H:%M")
    assert ((clock >= orders["open_time"]) & (clock < orders["close_time"])).all()


def test_noise_exists_in_both_directions():
    """Some fans barely click and some non-fans click, so a perfect score is impossible."""
    tables = generate()
    fans = {u for u, tastes, _ in tables["user_truth"] if "spicy" in json.loads(tastes)}
    spicy = {p[0] for p in tables["products"] if "spicy" in json.loads(p[4])}
    clicks = pd.Series([u for _, u, p, _, action, _ in tables["interactions"]
                        if p in spicy and action != "seen"]).value_counts()
    active = set(clicks[clicks >= 2].index)
    assert fans - active
    assert active - fans


def test_two_runs_give_identical_files(data_dir, tmp_path):
    write_databases(tmp_path / "poc.db", tmp_path / "truth.db")
    for name in ("poc.db", "truth.db"):
        assert (tmp_path / name).read_bytes() == (data_dir / name).read_bytes()
