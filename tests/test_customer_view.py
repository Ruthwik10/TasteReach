"""Phase 5: ranking offers for one customer."""
import re

import pandas as pd

import config
from core import db, ranking
from tests.test_ui import everything, open_app


def test_offers_are_nearby_and_popular_first(app_db):
    with db.connect() as conn:
        offers = ranking.nearby_offers(conn, "Riverside")
        serving = {m.name for m in db.list_merchants(conn) if "Riverside" in m.served_areas}
    assert set(offers["merchant"]) == serving
    assert offers["orders"].is_monotonic_decreasing


def test_ranking_puts_the_strongest_taste_first(app_db):
    with db.connect() as conn:
        offers = ranking.nearby_offers(conn, "Midtown")
    ranked = ranking.rank_offers(offers, pd.Series({"seafood": 5.0, "vintage": 2.0}))
    has = ranked["taste_tags"].map(lambda tags: 2 if "seafood" in tags else 1 if "vintage" in tags else 0)
    assert has.is_monotonic_decreasing and has.iloc[0] == 2
    assert sorted(ranked["product_id"]) == sorted(offers["product_id"])


def test_unknown_taste_falls_back_to_popular(app_db):
    with db.connect() as conn:
        offers = ranking.nearby_offers(conn, "Midtown")
    ranked = ranking.rank_offers(offers, pd.Series(dtype=float))
    assert list(ranked["product_id"]) == list(offers["product_id"])


def test_customer_tastes_agree_with_audiences(app_db):
    """Someone matches a taste here exactly when they are in that taste's audience."""
    with db.connect() as conn:
        audience = set(ranking.matched_actions(conn, "m_threads", "sneakers")["user_id"])
        for user_id, _ in ranking.sample_customers(conn, 200):
            assert ("sneakers" in ranking.customer_tastes(conn, user_id).index) == (user_id in audience)


def test_only_consenting_customers_are_sampled(app_db):
    with db.connect() as conn:
        sample = ranking.sample_customers(conn, config.SAMPLE_CUSTOMERS)
        consent = dict(conn.execute("SELECT user_id, consent FROM users").fetchall())
    assert len(set(sample)) == config.SAMPLE_CUSTOMERS
    assert all(consent[user_id] for user_id, _ in sample)


def test_every_sampled_customer_opens_without_user_ids(app_db):
    at = open_app("customer_view")
    for number in range(config.SAMPLE_CUSTOMERS):
        at.main.selectbox[0].set_value(number).run()
        assert not at.exception and not at.error
        assert not re.search(r"u_\d{5}|user_id", everything(at) + str(at.main.selectbox[0].options))
