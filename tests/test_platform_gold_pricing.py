"""D-160: dollar invoices need no exchange rate, a missing needed rate is incomplete, and no future price is used.

The SQL the helpers build is plain, so it is run here against small made-up tables in SQLite.
"""

import sqlite3

import pytest

from aml_platform.gold import pricing


@pytest.fixture
def db():
    """Made-up invoices, exchange rates and price ranges."""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE invoice (invoice_id TEXT, issue_date TEXT, hs_code TEXT, currency_code TEXT, total_amount TEXT, unit_price TEXT);
        CREATE TABLE fx (rate_date TEXT, from_currency TEXT, to_currency TEXT, rate TEXT);
        CREATE TABLE price (hs_code TEXT, effective_from TEXT, effective_to TEXT, currency_code TEXT,
                            price_low TEXT, price_typical TEXT, price_high TEXT);
        INSERT INTO invoice VALUES ('USD1', '2026-05-10', 'H1', 'USD', '1000.00', '10.0000'),
                                   ('EUR1', '2026-05-10', 'H1', 'EUR', '1000.00', '10.0000'),
                                   ('EUR2', '2026-05-11', 'H1', 'EUR', '1000.00', '10.0000'),
                                   ('GAP1', '2026-06-20', 'H1', 'USD', '1.00', '1.0000'),
                                   ('FUT1', '2026-07-05', 'H1', 'USD', '1.00', '1.0000'),
                                   ('NOH1', '2026-05-10', 'H9', 'USD', '1.00', '1.0000');
        INSERT INTO fx VALUES ('2026-05-10', 'EUR', 'USD', '1.10'), ('2026-05-12', 'EUR', 'USD', '1.20');
        INSERT INTO price VALUES ('H1', '2026-01-01', '2026-06-15', 'USD', '8', '10', '12'),
                                 ('H1', '2026-07-01', NULL, 'USD', '80', '100', '120');
        """
    )
    return con


def rows(db, sql):
    """Output: the query's rows as dictionaries keyed by invoice."""
    return {r["invoice_id"]: dict(r) for r in db.execute(sql)}


def test_a_dollar_invoice_has_rate_one_even_when_the_rate_table_has_no_row(db):
    found = rows(db, pricing.invoices_in_dollars("invoice", "fx"))["USD1"]
    assert (found["rate_used"], found["total_usd"], found["unit_usd"], found["fx_missing"]) == (1.0, 1000.0, 10.0, 0)


def test_another_currency_uses_the_rate_of_its_own_issue_date(db):
    found = rows(db, pricing.invoices_in_dollars("invoice", "fx"))["EUR1"]
    assert (found["rate_used"], round(found["total_usd"], 2), found["fx_missing"]) == (1.10, 1100.0, 0)


def test_a_missing_needed_rate_is_incomplete_and_no_nearby_rate_is_used(db):
    found = rows(db, pricing.invoices_in_dollars("invoice", "fx"))["EUR2"]  # rates exist on the 10th and the 12th only
    assert found["fx_missing"] == 1 and found["total_usd"] is None and found["rate_used"] is None


def test_every_invoice_appears_once(db):
    assert db.execute(f"SELECT count(*) FROM ({pricing.invoices_in_dollars('invoice', 'fx')})").fetchone()[0] == 6


def test_the_price_range_in_force_on_the_issue_date_is_used(db):
    found = rows(db, pricing.reference_prices("invoice", "price", "2026-12-31"))
    assert (found["USD1"]["price_typical"], found["USD1"]["price_missing"]) == ("10", 0)
    assert (found["FUT1"]["price_typical"], found["FUT1"]["price_missing"]) == ("100", 0)


def test_a_range_that_starts_after_the_day_is_never_used_for_an_earlier_judgement(db):
    found = rows(db, pricing.reference_prices("invoice", "price", "2026-06-30"))
    assert "FUT1" not in found  # issued after the day: not evidence yet
    assert found["GAP1"]["price_missing"] == 1  # the July range exists in the table but starts after 30 June
    assert found["GAP1"]["price_typical"] is None


def test_a_gap_or_an_unknown_goods_type_is_flagged_never_filled_with_another_price(db):
    found = rows(db, pricing.reference_prices("invoice", "price", "2026-12-31"))
    assert found["NOH1"]["price_missing"] == 1 and found["NOH1"]["price_typical"] is None
    assert found["GAP1"]["price_missing"] == 1  # 20 June lies in the gap 16 to 30 June: even later, no price is invented
