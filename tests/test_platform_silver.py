"""The Silver layer, run in a stand-in that executes its SQL in SQLite (aml_platform/silver/local.py).

These show the program's own logic: what it types, rejects, repeats, links, hides and reports. They
cannot show that real Spark or Delta accept any statement, or that the Python functions run on
Databricks' workers. That is first seen in a separately approved run.
"""

import json
import re
import shutil
import socket
import subprocess
import sys
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from aml_platform import model
from aml_platform.bronze import Places as BronzePlaces
from aml_platform.bronze import audit as bronze_audit
from aml_platform.bronze import contract as bronze_contract
from aml_platform.bronze import loader, release
from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.cloud import launch as shared
from aml_platform.generator import writer
from aml_platform.generator.config import HALF_PART
from aml_platform.silver import (
    LINEAGE_NAMES,
    STEPS,
    STREAM,
    Places,
    checks,
    contract,
    job,
    launch,
    load,
    practice,
    rules,
    tables,
    transform,
    values,
)
from aml_platform.silver.local import SilverSpark, plain

KEY = "unit-test-key-not-a-secret"
CATALOG = DATASETS["normal"]["catalog"]
BRONZE = BronzePlaces(CATALOG)
SILVER = Places(CATALOG)
PRACTICE = Places.practice(CATALOG)
NOW = "2026-12-01T10:00:00Z"
OPEN_TABLES = [p for p in contract.tables() if not p.restricted]


def runner(spark):
    return cloud_job.sql_runner(spark)


def one(spark, query: str):
    return next(iter(runner(spark)(query)[0].values()))


# ── the typing and token functions, alone ──
def test_text_is_trimmed_and_blank_means_missing():
    assert transform.text("  a b ") == "a b"
    assert transform.text("   ") is None and transform.text("") is None and transform.text(None) is None


def test_codes_are_trimmed_and_in_capitals():
    assert transform.code(" usd ") == "USD" and transform.code("gb") == "GB"
    assert transform.code("") is None


@pytest.mark.parametrize("text", ["2026-02-30", "2026-6-8", "26-06-08", "2026/06/08", "2026-06-08T00:00:00Z", "٢٠٢٦-٠٦-٠٨", "x", "2026-13-01"])
def test_a_date_must_be_exactly_year_month_day_and_real(text):
    assert transform.to_date(text) is None


def test_a_good_date_is_a_date():
    assert transform.to_date(" 2026-06-08 ") == date(2026, 6, 8)
    assert transform.to_date("2024-02-29") == date(2024, 2, 29)


@pytest.mark.parametrize("text", ["12.5", "1e3", "1,000", "٣", "", "abc", "2147483648"])
def test_a_whole_number_is_plain_digits_that_fit_32_bits(text):
    assert transform.to_int(text) is None


def test_whole_numbers_are_read():
    assert transform.to_int("42") == 42 and transform.to_int("-7") == -7 and transform.to_int("2147483647") == 2**31 - 1


def test_booleans_are_true_or_false_only():
    assert transform.to_bool("TRUE") is True and transform.to_bool(" false ") is False
    for text in ("yes", "1", "0", "t", "", None):
        assert transform.to_bool(text) is None


@pytest.mark.parametrize(
    "text, precision, scale",
    [("12,50", 18, 2), ("1.005", 18, 2), ("1e3", 18, 2), ("abc", 18, 2), ("", 18, 2), ("1234567", 5, 2), ("99999.99", 5, 2), ("٣.١", 18, 2)],
)
def test_a_decimal_is_refused_rather_than_rounded_or_cut(text, precision, scale):
    assert transform.to_decimal(text, precision, scale) is None


def test_a_decimal_keeps_its_exact_value():
    assert transform.to_decimal("841.44", 18, 2) == Decimal("841.44")
    assert transform.to_decimal("1.500", 18, 2) == Decimal("1.50")  # extra zeros lose nothing
    assert transform.to_decimal("-0.5", 18, 2) == Decimal("-0.50")
    assert transform.to_decimal("999.99", 5, 2) == Decimal("999.99")
    assert transform.to_decimal("1.000000000000000000", 38, 18) == Decimal(1)


def test_times_are_put_in_utc_and_must_have_a_zone():
    utc = datetime(2026, 6, 18, 6, 28, 40, tzinfo=UTC)
    assert transform.to_timestamp("2026-06-18T06:28:40Z") == utc
    assert transform.to_timestamp("2026-06-18T08:28:40+02:00") == utc
    assert transform.to_timestamp("2026-06-18T08:28:40+0200") == utc
    assert transform.to_timestamp("2026-06-18 01:58:40-04:30") == utc
    assert transform.to_timestamp("2026-06-18T06:28:40.5Z").microsecond == 500000
    for bad in ("2026-06-18T06:28:40", "2026-06-18", "2026-06-18T25:00:00Z", "2026-02-30T01:00:00Z", "2026-06-18T06:28:40+25:00", "2026-06-18T06:28:40+02:75", "now", ""):
        assert transform.to_timestamp(bad) is None


def test_a_time_with_no_zone_is_told_apart_from_a_time_that_is_wrong():
    assert transform.timestamp_has_no_zone("2026-06-18 06:28:40") is True
    assert transform.timestamp_has_no_zone("2026-06-18T06:28:40") is True
    assert transform.timestamp_has_no_zone("2026-06-18T06:28:40Z") is False
    assert transform.timestamp_has_no_zone("2026-02-30T06:28:40") is False
    assert transform.timestamp_has_no_zone("junk") is False


def test_a_token_hides_the_value_but_equal_values_still_match():
    token = transform.make_token(KEY)
    first = token("Pat.Example@Example.com", "email")
    assert first == token(" pat.example@example.com ", "email")  # capitals mean nothing in an e-mail
    assert len(first) == 64 and "pat" not in first.lower()
    assert token("SYN-ID-1", "national_id") != token("SYN-ID-2", "national_id")
    assert token("same", "email") != token("same", "phone_number")  # a field never matches another
    assert token("SYN-ID-1", "national_id") == token("SYN-ID-1", "national_id")
    assert token(" ", "email") is None and token(None, "email") is None


def test_another_key_gives_other_tokens():
    assert transform.make_token("one")("x", "email") != transform.make_token("two")("x", "email")


def test_the_token_key_is_never_stored_in_a_function_name_or_description():
    for name, function, kind in transform.functions(KEY):
        assert KEY not in name and KEY not in kind and KEY not in (function.__doc__ or "")


# ── what the design says about Silver ──
def test_there_are_25_units_and_27_tables_filled_from_a_feed():
    assert len(contract.units()) == 25 and len(contract.tables()) == 27
    assert sum(p.restricted for p in contract.tables()) == 2
    assert set(STEPS["silver"]) >= {"bronze_rows", "payments", "silver_rows", "tables"}
    assert STEPS["silver"]["tables"] == 27


def test_a_unit_comes_after_every_unit_it_points_at():
    seen = set()
    for unit in contract.units():
        for link in unit.links():
            parent = model.tables()[link.target]["source_feed"]
            assert parent in seen or parent == unit.feed, (unit.feed, link)
        seen.add(unit.feed)


def test_tables_that_point_at_each_other_in_a_loop_are_refused():
    one_unit = contract.Unit("a", (contract.Part("silver.a", (), (), (), (contract.Link("x", "silver.b", "k"),), False),))
    other = contract.Unit("b", (contract.Part("silver.b", (), (), (), (contract.Link("y", "silver.a", "k"),), False),))
    with pytest.raises(ValueError, match="loop"), pytest.MonkeyPatch.context() as patch:
        patch.setattr(contract, "_feed_of", lambda full: full.split(".")[1])
        contract._order({"a": one_unit, "b": other})


def test_only_a_payment_points_at_its_own_table():
    assert [u.feed for u in contract.units() if u.self_linked] == ["payment_transaction"]


def test_a_restricted_table_does_not_wait_for_its_own_main_table():
    for feed in ("customer", "counterparty"):
        unit = contract.unit(feed)
        assert len(unit.parts) == 2 and unit.parts[1].restricted
        assert all(link.target != unit.main.full for link in unit.links())
        assert any(link.target == unit.main.full for link in unit.parts[1].links)  # still checked later


def test_every_sent_column_has_a_raw_column_and_every_other_one_is_worked_out():
    for unit in contract.units():
        raw = bronze_contract.feeds()[unit.feed]
        derived = model.spec().DERIVED_COLUMNS
        for part in unit.parts:
            for col in part.columns:
                if col.how == "derived":
                    assert col.name in derived[part.full] and col.raw is None
                else:
                    assert col.raw in raw, (part.full, col.name)


def test_protected_columns_are_tokens_filled_from_their_raw_values():
    tokens = {(p.full, c.name): c.raw for p in contract.tables() for c in p.columns if c.how == "token"}
    assert tokens[("silver_restricted.customer_pii", "email_token")] == "email"
    assert tokens[("silver.ip_address", "ip_token")] == "ip_address_text"
    assert len(tokens) == 10


def test_each_decimal_size_has_a_function():
    names = {name for name, _, _ in transform.functions(KEY)}
    for precision, scale in contract.decimals():
        assert f"silver_dec_{precision}_{scale}" in names


def test_every_function_the_sql_calls_is_registered():
    names = {name for name, _, _ in transform.functions(KEY)}
    called = set()
    for unit in contract.units():
        statements, _ = load.views(unit, SILVER)
        for statement in statements:
            called |= set(re.findall(r"\b(silver_[a-z0-9_]+)\(", statement))
    assert called and called <= names


# ── the rules ──
def test_the_first_rule_is_the_bronze_status_and_the_last_local_one_is_the_repeat():
    unit = contract.unit("payment_transaction")
    ordered = rules.local_rules(unit)
    assert ordered[0].id == "BRONZE_STATUS" and ordered[-1].id == "DUPLICATE_KEY_CONFLICT"
    ids = [r.id for r in ordered]
    assert ids.index("TYPE_CAST:amount") < ids.index("REQUIRED:amount") < ids.index(rules.NO_RATE)
    assert ids.index(rules.NO_RATE) < ids.index(practice.check_id("payment_transaction", "amount > 0"))


def test_every_design_rule_of_a_table_is_a_row_rule():
    for unit in contract.units():
        wanted = sum(len(p.checks) for p in unit.parts)
        assert len([r for r in rules.local_rules(unit) if r.id.startswith("CHECK:")]) == wanted


def test_every_link_is_a_rule_that_waits_for_its_parent():
    unit = contract.unit("account_holder")
    _, linked = rules.linked_rules(unit, SILVER)
    assert [r.id for r in linked] == ["DUPLICATE_KEY_CONFLICT", "MISSING_PARENT:account_id", "MISSING_PARENT:customer_id"]


def test_text_put_into_sql_is_quoted():
    assert rules.sql_text("it's") == "'it''s'"
    for unit in contract.units():
        for rule in rules.local_rules(unit):
            assert rule.reason and rule.id


def test_a_quarantine_reason_is_in_words_and_names_no_value():
    for unit in contract.units():
        for rule in [*rules.local_rules(unit), *rules.linked_rules(unit, SILVER)[1]]:
            assert not re.search(r"SYN-|@example", rule.reason)


# ── the stand-in itself ──
def test_the_stand_in_stores_numbers_as_numbers_so_a_rule_cannot_pass_by_accident():
    spark = SilverSpark(shared.ROOT)
    spark.sql(f"CREATE TABLE {CATALOG}.silver.t (`a` DECIMAL(18,2) NOT NULL, `ok` BOOLEAN) USING DELTA")
    spark.sql(f"ALTER TABLE {CATALOG}.silver.t ADD CONSTRAINT t_check_1 CHECK (a > 0)")
    spark.sql(f"INSERT INTO {CATALOG}.silver.t (`a`) SELECT 5")
    with pytest.raises(Exception, match="CHECK"):
        spark.sql(f"INSERT INTO {CATALOG}.silver.t (`a`) SELECT -1")


def test_the_stand_in_turns_function_results_into_plain_values():
    assert plain(True) == 1 and plain(date(2026, 1, 2)) == "2026-01-02" and plain(Decimal("1.5")) == 1.5
    assert plain(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)) == "2026-01-02 03:04:05" and plain("x") == "x"


def fresh(places=PRACTICE, key=KEY):
    """A new stand-in with the Silver objects, and the functions registered."""
    spark = SilverSpark(shared.ROOT)
    run_sql = runner(spark)
    transform.register(spark, key)
    tables.provision(run_sql, places, practice.FEEDS if places is PRACTICE else None)
    return spark, run_sql


# ── the practice on made-up broken rows ──
@pytest.fixture(scope="module")
def practiced():
    spark, run_sql = fresh()
    done = practice.self_test(spark, run_sql, PRACTICE, "SLV_TEST", NOW)
    return spark, run_sql, done


def quarantined(run_sql, transaction_id: str) -> list[dict]:
    return run_sql(
        f"SELECT `rule_id`, `reason`, `resolution_status`, `raw_payload` FROM {PRACTICE.quarantine} "
        f"WHERE `raw_payload` LIKE '%\"transaction_id\":\"{transaction_id}\"%'"
    )


def test_the_practice_catches_exactly_the_planted_faults(practiced):
    done = practiced[2]
    assert done["ok"] is True and done["found"] == done["expected"]
    assert done["builds_again_add_nothing"] is True and done["tampering"]["ok"] is True


@pytest.mark.parametrize(
    "transaction, rule",
    [
        ("TXN-12", rules.NO_RATE),
        ("TXN-5", "TYPE_CAST:amount"),
        ("TXN-6", "TIMESTAMP_NO_ZONE:event_ts"),
        ("TXN-7", practice.check_id("payment_transaction", "amount > 0")),
        ("TXN-8", "MISSING_PARENT:beneficiary_counterparty_id"),
        ("TXN-9", "DUPLICATE_KEY_CONFLICT"),
        ("TXN-10", "MISSING_PARENT:originator_account_id"),
        ("TXN-11", "BRONZE_STATUS"),
    ],
)
def test_each_planted_fault_is_quarantined_with_its_own_rule_and_a_reason(practiced, transaction, rule):
    found = quarantined(practiced[1], transaction)
    assert {r["rule_id"] for r in found} == {rule}
    assert all(r["reason"] and r["resolution_status"] == "OPEN" for r in found)


def test_both_sides_of_a_conflicting_repeat_are_quarantined_and_neither_is_loaded(practiced):
    run_sql = practiced[1]
    assert len(quarantined(run_sql, "TXN-9")) == 2
    assert one(practiced[0], f"SELECT count(*) FROM {PRACTICE.table('silver.payment_transaction')} WHERE `transaction_id` = 'TXN-9'") == 0


def test_an_identical_repeat_is_kept_once_and_counted(practiced):
    assert one(practiced[0], f"SELECT count(*) FROM {PRACTICE.table('silver.payment_transaction')} WHERE `transaction_id` = 'TXN-1'") == 1
    assert practiced[2]["found"]["repeats_collapsed"] == 1


def test_a_good_row_is_standardised_not_rejected(practiced):
    spark = practiced[0]
    pay = PRACTICE.table("silver.payment_transaction")
    row = runner(spark)(f"SELECT * FROM {pay} WHERE `transaction_id` = 'TXN-2'")[0]
    assert row["event_ts"] == "2026-06-12 10:00:00"  # 12:00 at +02:00 is 10:00 UTC
    assert row["event_date"] == "2026-06-12" and row["currency_code"] == "USD"
    assert row["amount"] == 250.5 and row["amount_usd"] == 250.5 and row["fx_rate_date"] == "2026-06-12"
    assert one(spark, f"SELECT `country_code` FROM {PRACTICE.table('silver.country')} WHERE `country_code` = 'US'") == "US"


def test_a_missing_exchange_rate_uses_the_latest_earlier_one_and_says_which(practiced):
    row = runner(practiced[0])(f"SELECT * FROM {PRACTICE.table('silver.payment_transaction')} WHERE `transaction_id` = 'TXN-3'")[0]
    assert row["fx_rate_date"] == "2026-06-10" and row["amount_usd"] == 100.0  # 80 x 1.25


def test_a_waiting_row_is_loaded_and_marked_fixed_when_its_parent_arrives(practiced):
    spark, run_sql = practiced[0], practiced[1]
    assert one(spark, f"SELECT count(*) FROM {PRACTICE.table('silver.payment_transaction')} WHERE `transaction_id` = 'TXN-LATE'") == 1
    lines = quarantined(run_sql, "TXN-LATE")
    assert sorted(r["resolution_status"] for r in lines) == ["FIXED", "OPEN"]  # history is kept


def test_a_payment_waits_for_its_exchange_rate_and_is_loaded_when_it_arrives(practiced):
    spark, run_sql = practiced[0], practiced[1]
    row = runner(spark)(f"SELECT * FROM {PRACTICE.table('silver.payment_transaction')} WHERE `transaction_id` = 'TXN-4'")[0]
    assert row["fx_rate_date"] == "2026-06-20" and row["amount_usd"] == 104.0  # 80 x 1.30, the rate that came later
    assert sorted(r["resolution_status"] for r in quarantined(run_sql, "TXN-4")) == ["FIXED", "OPEN"]


def test_a_payment_that_never_gets_a_rate_keeps_waiting_and_is_looked_at_each_run(practiced):
    run_sql = practiced[1]
    assert [r["resolution_status"] for r in quarantined(run_sql, "TXN-12")] == ["OPEN"]
    again = load.build(run_sql, PRACTICE, "SLV_AGAIN", NOW, practice.FEEDS)
    assert again["payment_transaction"]["bronze_rows_seen"] >= 1 and len(quarantined(run_sql, "TXN-12")) == 1


def test_the_day_comes_from_the_time_in_utc_not_from_the_time_as_written(practiced):
    row = runner(practiced[0])(f"SELECT * FROM {PRACTICE.table('silver.payment_transaction')} WHERE `transaction_id` = 'TXN-13'")[0]
    assert row["event_ts"] == "2026-06-13 04:30:00"  # 23:30 at -05:00 is already the next day in UTC
    assert row["event_date"] == "2026-06-13" and row["fx_rate_date"] == "2026-06-13"


def test_a_unit_that_stopped_between_its_two_tables_is_finished_by_the_next_build():
    spark, run_sql = fresh()
    practice.self_test(spark, run_sql, PRACTICE, "SLV_ONE", NOW)
    pii = PRACTICE.table("silver_restricted.customer_pii")
    spark.db.execute(f'DELETE FROM "{pii}"')  # as if the build stopped after the first table
    built = load.build(run_sql, PRACTICE, "SLV_TWO", NOW, practice.FEEDS)
    assert one(spark, f"SELECT count(*) FROM {pii}") == 1
    assert one(spark, f"SELECT count(*) FROM {PRACTICE.table('silver.customer')}") == 1  # not added twice
    assert built["customer"]["loaded"] == 0 and checks.failed(
        [r for r in checks.run(run_sql, PRACTICE, practice.FEEDS) if r.severity == "BLOCK"]
    ) == []


def test_a_later_row_with_a_known_key_but_other_values_is_quarantined_and_the_first_one_stays():
    spark, run_sql = fresh()
    practice.self_test(spark, run_sql, PRACTICE, "SLV_ONE", NOW)
    changed = practice.account("ACC-1", currency_code="EUR")
    practice.insert_rows(spark, run_sql, PRACTICE, [("account", changed, {"source": "practice/file_9.parquet"})])
    built = load.build(run_sql, PRACTICE, "SLV_TWO", NOW, practice.FEEDS)
    assert built["account"]["by_rule"] == {"DUPLICATE_KEY_CONFLICT": 1} and built["account"]["loaded"] == 0
    assert one(spark, f"SELECT `currency_code` FROM {PRACTICE.table('silver.account')} WHERE `account_id` = 'ACC-1'") == "USD"
    blocking = [r for r in checks.run(run_sql, PRACTICE, practice.FEEDS) if r.severity == "BLOCK"]
    assert checks.failed(blocking) == []  # the new row is accounted for: it is in the quarantine


def test_a_second_copy_of_a_row_already_in_silver_changes_nothing():
    spark, run_sql = fresh()
    practice.self_test(spark, run_sql, PRACTICE, "SLV_ONE", NOW)
    before = job.table_rows(run_sql, PRACTICE)
    practice.insert_rows(spark, run_sql, PRACTICE, [("account", practice.account("ACC-1"), {"source": "practice/file_9.parquet"})])
    built = load.build(run_sql, PRACTICE, "SLV_TWO", NOW, practice.FEEDS)
    assert built["account"]["loaded"] == 0 and built["account"]["newly_quarantined"] == 0
    assert job.table_rows(run_sql, PRACTICE) == before
    assert checks.failed([r for r in checks.run(run_sql, PRACTICE, practice.FEEDS) if r.severity == "BLOCK"]) == []


def test_unusual_text_is_kept_exactly_apart_from_its_edges():
    spark, run_sql = fresh()
    practice.self_test(spark, run_sql, PRACTICE, "SLV_ONE", NOW)
    odd = "'); DROP TABLE x; -- é😀 \"quoted\" `tick` %_ \\ backslash " + "L" * 5000
    practice.insert_rows(spark, run_sql, PRACTICE, [("payment_transaction", practice.payment("TXN-ODD", reference_text=f"  {odd}  "), {})])
    load.build(run_sql, PRACTICE, "SLV_TWO", NOW, practice.FEEDS)
    kept = one(spark, f"SELECT `reference_text` FROM {PRACTICE.table('silver.payment_transaction')} WHERE `transaction_id` = 'TXN-ODD'")
    assert kept == odd.strip()
    assert one(spark, f"SELECT count(*) FROM {PRACTICE.table('silver.account')}") == 3  # nothing was run as SQL


def test_a_row_pointing_at_a_row_that_comes_later_in_the_same_load_is_loaded(practiced):
    spark = practiced[0]
    pay = PRACTICE.table("silver.payment_transaction")
    found = {r["transaction_id"] for r in runner(spark)(f"SELECT `transaction_id` FROM {pay}")}
    assert {"TXN-REVERSAL", "TXN-ORIGINAL"} <= found


def test_a_row_whose_parent_was_rejected_stays_waiting_and_is_not_loaded(practiced):
    spark = practiced[0]
    assert one(spark, f"SELECT count(*) FROM {PRACTICE.table('silver.account_holder')} WHERE `account_id` = 'ACC-3'") == 0
    assert one(spark, f"SELECT count(*) FROM {PRACTICE.table('silver.account')} WHERE `account_id` = 'ACC-3'") == 0


def test_the_raw_row_of_a_rejected_one_is_kept_in_the_restricted_quarantine_only(practiced):
    assert any("12,50" in r["raw_payload"] for r in quarantined(practiced[1], "TXN-5"))
    assert SILVER.quarantine.endswith(".silver_restricted.quarantine_record")
    assert "silver_restricted" not in SILVER.table("silver.account")


def test_the_quarantine_is_only_ever_added_to():
    spark, run_sql = fresh()
    practice.insert_rows(spark, run_sql, PRACTICE, practice.first_rows())
    load.build(run_sql, PRACTICE, "SLV_A", NOW, practice.FEEDS)
    before = run_sql(f"SELECT `quarantine_id`, `raw_payload` FROM {PRACTICE.quarantine}")
    practice.insert_rows(spark, run_sql, PRACTICE, practice.second_rows())
    load.build(run_sql, PRACTICE, "SLV_B", NOW, practice.FEEDS)
    after = {r["quarantine_id"]: r["raw_payload"] for r in run_sql(f"SELECT `quarantine_id`, `raw_payload` FROM {PRACTICE.quarantine}")}
    assert all(after[r["quarantine_id"]] == r["raw_payload"] for r in before) and len(after) == len(before) + 2


def test_personal_data_is_a_token_in_the_open_tables_and_readable_only_in_the_restricted_one(practiced):
    spark, run_sql = practiced[0], practiced[1]
    pii = run_sql(f"SELECT * FROM {PRACTICE.table('silver_restricted.customer_pii')}")[0]
    assert pii["full_name"] == "Pat Example" and len(pii["email_token"]) == 64 and pii["email_token"] != "Pat.Example@example.com"
    open_tables = [PRACTICE.table(p.full) for p in OPEN_TABLES]
    for table in open_tables:
        for column in [r[1] for r in spark.db.execute(f'PRAGMA table_info("{table}")')]:
            found = spark.db.execute(
                f'SELECT count(*) FROM "{table}" WHERE CAST("{column}" AS TEXT) LIKE \'%Pat%Example%\' '
                f'OR CAST("{column}" AS TEXT) LIKE \'%SYN-ID-0001%\' OR CAST("{column}" AS TEXT) LIKE \'%Made Up Street%\''
            ).fetchone()[0]
            assert found == 0, (table, column)


def test_an_address_is_tokenised_from_street_and_postal_code(practiced):
    token = one(practiced[0], f"SELECT `address_token` FROM {PRACTICE.table('silver.customer')} WHERE `customer_id` = 'CUS-1'")
    assert token == transform.make_token(KEY)("1 Made Up Street|SYN-001", "address")


def test_the_practice_can_be_run_again_after_a_stopped_run():
    spark, run_sql = fresh()
    first = practice.self_test(spark, run_sql, PRACTICE, "SLV_ONE", NOW)
    second = practice.self_test(spark, run_sql, PRACTICE, "SLV_TWO", NOW)
    assert first["ok"] and second["ok"] and second["found"] == first["found"]


def test_before_and_after_examples_come_with_the_practice(practiced):
    pairs = practiced[2]["examples"]
    assert len(pairs) == 3 and all(p["before"] and p["after"] and p["note"] for p in pairs)
    assert "T" in pairs[0]["before"]["event_ts"] and "T" not in pairs[0]["after"]["event_ts"]


def practice_does_not_pass() -> bool:
    """Output: True when the practice reports a wrong answer, or the tables refuse a row (both stop the run)."""
    spark, run_sql = fresh()
    try:
        return practice.self_test(spark, run_sql, PRACTICE, "SLV_M", NOW)["ok"] is False
    except Exception:  # noqa: BLE001  # the table's own NOT NULL or CHECK rule refused a row: the run stops as well
        return True


def test_the_practice_fails_when_a_rule_is_removed(monkeypatch):
    real = rules.local_rules
    monkeypatch.setattr(rules, "local_rules", lambda unit: [r for r in real(unit) if r.id != rules.NO_RATE])
    assert practice_does_not_pass()


def test_the_practice_fails_when_the_conflicting_repeat_rule_is_removed(monkeypatch):
    real = rules.local_rules
    monkeypatch.setattr(
        rules, "local_rules", lambda unit: [r for r in real(unit) if r.id != "DUPLICATE_KEY_CONFLICT"]
    )
    assert practice_does_not_pass()


def test_the_practice_fails_when_the_rate_window_is_wider(monkeypatch):
    monkeypatch.setattr(load, "FX_MAX_AGE_DAYS", 30)
    assert practice_does_not_pass()


def test_the_practice_fails_when_a_time_with_no_zone_is_guessed(monkeypatch):
    def guess(value):
        found = transform.text(value)
        return datetime.fromisoformat(found.replace(" ", "T").rstrip("Z")).replace(tzinfo=UTC) if found else None

    monkeypatch.setattr(transform, "to_timestamp", guess)
    monkeypatch.setattr(transform, "timestamp_has_no_zone", lambda value: False)
    assert practice_does_not_pass()


def test_the_practice_fails_when_a_personal_value_would_be_stored_as_its_own_token(monkeypatch):
    monkeypatch.setattr(transform, "make_token", lambda key: lambda value, field: transform.text(value))
    assert practice_does_not_pass()


def test_the_practice_requires_that_only_the_planted_change_breaks_a_blocking_check(practiced):
    assert practiced[2]["tampering"]["found"] == [
        "silver.account every_bronze_row_accounted_for",
        "silver.account every_silver_row_traces_to_bronze",
    ]


def test_the_practice_fails_when_the_second_table_of_a_unit_is_not_written(monkeypatch):
    real = load.insert_sql
    monkeypatch.setattr(
        load,
        "insert_sql",
        lambda unit, number, *rest: "SELECT 1" if number == 1 else real(unit, number, *rest),
    )
    assert practice_does_not_pass()


def test_the_practice_fails_when_a_decimal_is_rounded_instead_of_refused(monkeypatch):
    def rounding(value, precision, scale):
        found = transform.text(value)
        try:
            return Decimal(found.replace(",", ".")).quantize(Decimal(1).scaleb(-scale)) if found else None
        except Exception:  # noqa: BLE001
            return None

    monkeypatch.setattr(transform, "to_decimal", rounding)
    assert practice_does_not_pass()


# ── Silver built from real-shaped Bronze data ──
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """Three small parts, one save per table per part, each accepted."""
    base = tmp_path_factory.mktemp("made")
    layout = cloud_job.layout_for(str(base), CATALOG)
    writer.generate(HALF_PART, layout, parts=3, save_by="part")
    writer.accept_parts(layout, HALF_PART, 3, "CHK_TEST")
    return base


class Stack:
    """A stand-in holding Bronze loaded from the small data, and the Silver objects."""

    def __init__(self, tmp_path, made, parts: int = 3):
        self.volumes = tmp_path / "volumes"
        shutil.copytree(made, self.volumes)
        self.layout = cloud_job.layout_for(str(self.volumes), CATALOG)
        self.spark = SilverSpark(self.volumes)
        self.run_sql = runner(self.spark)
        self.releases = tmp_path / "releases"
        bronze_tables.provision(self.run_sql, BRONZE, ["landing.releases"])
        transform.register(self.spark, KEY)
        tables.provision(self.run_sql, SILVER)
        self.more(parts)

    def more(self, parts: int) -> None:
        """Releases and loads Bronze up to a part."""
        release.publish(self.layout, HALF_PART, self.releases, parts)
        loader.load(self.spark, self.run_sql, BRONZE, self.layout.landing, self.releases, code_version="t")

    def build(self) -> dict:
        return load.build(self.run_sql, SILVER, "SLV_T", NOW)

    def counts(self) -> dict[str, int]:
        return job.table_rows(self.run_sql, SILVER)

    def bronze_rows(self) -> int:
        return sum(n for n, _, _ in job.bronze_fingerprint(self.run_sql, SILVER).values())


@pytest.fixture(scope="module")
def built(tmp_path_factory, made):
    """Silver built once from all three parts, then again, with the checks. Tests must not change it."""
    stack = Stack(tmp_path_factory.mktemp("built"), made)
    stack.before = job.bronze_fingerprint(stack.run_sql, SILVER)
    stack.first = stack.build()
    stack.second = stack.build()
    stack.after = job.bronze_fingerprint(stack.run_sql, SILVER)
    stack.results = checks.run(stack.run_sql, SILVER)
    return stack


def test_every_bronze_row_is_in_silver_and_the_two_restricted_tables_add_theirs(built):
    held = built.counts()
    extra = held["silver_restricted.customer_pii"] + held["silver_restricted.counterparty_pii"]
    assert sum(held.values()) == built.bronze_rows() + extra
    assert held["silver.payment_transaction"] == one(built.spark, f"SELECT count(*) FROM {SILVER.bronze_table('payment_transaction')}")


def test_nothing_clean_is_rejected_or_repeated(built):
    totals = job.totals(built.first)
    assert totals["rejected_by_rule"] == {} and totals["repeats_collapsed"] == 0
    assert one(built.spark, f"SELECT count(*) FROM {SILVER.quarantine}") == 0


def test_building_again_adds_nothing(built):
    again = job.totals(built.second)
    assert (again["loaded"], again["newly_quarantined"], again["fixed"], again["bronze_rows_seen"]) == (0, 0, 0, 0)


def test_all_checks_pass_on_clean_data(built):
    assert checks.failed(built.results) == []
    ids = {r.rule_id for r in built.results}
    assert {"every_bronze_row_accounted_for", "every_silver_row_traces_to_bronze", "key_unique", "audit_chain_intact"} <= ids
    assert any(i.startswith("link:") for i in ids) and any(i.startswith("token_is_not_a_raw_value:") for i in ids)
    assert any(r.severity == "BLOCK" for r in built.results) and any(r.severity == "WARN" for r in built.results)


def test_building_changes_no_bronze_row(built):
    assert built.before == built.after


def test_every_silver_row_names_the_bronze_row_it_came_from(built):
    for unit in contract.units():
        for part in unit.parts:
            table = SILVER.table(part.full)
            orphans = one(
                built.spark,
                f"SELECT count(*) FROM {table} s LEFT JOIN {SILVER.bronze_table(unit.feed)} b "
                "ON b.record_hash = s._record_hash AND b.source_file = s._source_file AND b.batch_id = s._batch_id "
                "WHERE b.record_hash IS NULL",
            )
            assert orphans == 0, part.full
            names = [r[1] for r in built.spark.db.execute(f'PRAGMA table_info("{table}")')]
            assert all(n in names for n in LINEAGE_NAMES)


def test_times_are_the_source_times_in_utc_and_dates_come_from_them(built):
    wrong = one(
        built.spark,
        f"SELECT count(*) FROM {SILVER.table('silver.payment_transaction')} s JOIN {SILVER.bronze_table('payment_transaction')} b "
        "ON b.transaction_id = s.transaction_id WHERE s.event_ts <> replace(replace(b.event_ts, 'T', ' '), 'Z', '') "
        "OR s.event_date <> substr(b.event_ts, 1, 10)",
    )
    assert wrong == 0


def test_the_dollar_amount_is_worked_out_independently_and_matches(built):
    run_sql = built.run_sql
    rates = {(r["rate_date"], r["from_currency"]): Decimal(r["rate"]) for r in run_sql(f"SELECT * FROM {SILVER.bronze_table('fx_rate')}")}
    checked = 0
    for r in run_sql(
        f"SELECT b.transaction_id, b.amount, b.currency_code, substr(b.event_ts, 1, 10) AS day, s.amount_usd, s.fx_rate_date "
        f"FROM {SILVER.bronze_table('payment_transaction')} b JOIN {SILVER.table('silver.payment_transaction')} s "
        "ON s.transaction_id = b.transaction_id"
    ):
        expected = (Decimal(r["amount"]) * rates[(r["day"], r["currency_code"].upper())]).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
        assert abs(Decimal(str(r["amount_usd"])) - expected) <= Decimal("0.01"), r
        assert r["fx_rate_date"] == r["day"]
        checked += 1
    assert checked > 20


def test_no_open_table_holds_a_raw_personal_value(built):
    """A company's name is kept open on purpose (the design's `business.legal_name`), so only people's values are looked for."""
    run_sql = built.run_sql
    raw = {
        row["v"]
        for feed, column in (("customer", "national_id"), ("customer", "email"), ("customer", "phone_number"), ("customer", "full_name"), ("customer", "street_address"))
        for row in run_sql(
            f"SELECT DISTINCT `{column}` AS v FROM {SILVER.bronze_table(feed)} WHERE `customer_type` = 'INDIVIDUAL'"
        )
    }
    assert len(raw) > 20
    for part in OPEN_TABLES:
        table = SILVER.table(part.full)
        for column in [r[1] for r in built.spark.db.execute(f'PRAGMA table_info("{table}")')]:
            values = {str(r[0]) for r in built.spark.db.execute(f'SELECT DISTINCT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL LIMIT 20000')}
            assert not (values & raw), (part.full, column)


def test_the_person_matching_tokens_are_the_same_for_equal_values(built):
    run_sql = built.run_sql
    pairs = run_sql(
        f"SELECT b.email AS raw, p.email_token AS token FROM {SILVER.bronze_table('customer')} b "
        f"JOIN {SILVER.table('silver_restricted.customer_pii')} p ON p.customer_id = b.customer_id LIMIT 50"
    )
    token = transform.make_token(KEY)
    assert pairs and all(token(r["raw"], "email") == r["token"] for r in pairs)


def test_silver_never_reads_the_answer_key(built):
    asked = " ".join(built.spark.statements)
    assert not re.search(r"\.eval\.|scenario|ground_truth|is_illicit", asked)
    folder = model.SPEC_PATH.parents[2] / "aml_platform" / "silver"
    for path in folder.glob("*.py"):
        if path.name in ("local.py", "practice.py"):
            continue  # the rehearsal tool copies a whole local dataset; the practice names no real data
        assert not re.search(r"scenario|is_illicit|ANSWER_TABLES|\.eval\.|\"eval\"", path.read_text(encoding="utf-8")), path.name


def test_silver_is_not_part_of_the_code_that_decides_what_the_data_contains():
    """Editing Silver must not stop a dataset from accepting new parts, so the model file is not edited."""
    text = model.SPEC_PATH.read_text(encoding="utf-8")
    assert "_silver_run_id" not in text and "silver_stage" not in text


def test_silver_adds_a_separate_audit_chain_that_bronze_does_not_see(built):
    bronze_audit.append(built.spark, built.run_sql, SILVER, [("TEST", {})], STREAM, "silver_transform")
    assert bronze_audit.verify(built.run_sql, SILVER, STREAM) == (1, 0)
    assert bronze_audit.verify(built.run_sql, BRONZE)[1] == 0


def test_the_audit_chain_of_silver_catches_a_changed_line(built):
    stream = "silver_chain_probe"
    bronze_audit.append(built.spark, built.run_sql, SILVER, [("A", {}), ("B", {})], stream, "silver_transform")
    assert bronze_audit.verify(built.run_sql, SILVER, stream) == (2, 0)
    built.spark.db.execute(f'DROP TRIGGER "{SILVER.events} no UPDATE"')  # the table refuses edits; lift it for the probe
    built.spark.db.execute(f'UPDATE "{SILVER.events}" SET details_json = \'{{"x": 1}}\' WHERE stream_id = \'{stream}\' AND sequence_number = 1')
    assert bronze_audit.verify(built.run_sql, SILVER, stream)[1] > 0


# ── the checks must be able to fail ──
def failing(stack, mutate, revert) -> list[str]:
    """Breaks something in Silver, runs the checks, puts it back. Output: the BLOCK checks that failed."""
    mutate()
    try:
        return sorted(f"{r.table} {r.rule_id}" for r in checks.run(stack.run_sql, SILVER) if not r.passed and r.severity == "BLOCK")
    finally:
        revert()


def sqlite(stack, statement):
    stack.spark.db.execute(stack.spark._translate(statement))


def test_a_lost_silver_row_is_found(built):
    table = SILVER.table("silver.account")
    row = built.spark.db.execute(f'SELECT * FROM "{table}" LIMIT 1').fetchone()
    names = [d[0] for d in built.spark.db.execute(f'SELECT * FROM "{table}" LIMIT 1').description]
    marks = ", ".join("?" for _ in names)
    found = failing(
        built,
        lambda: built.spark.db.execute(f'DELETE FROM "{table}" WHERE account_id = ?', (row[0],)),
        lambda: built.spark.db.execute(f'INSERT INTO "{table}" VALUES ({marks})', tuple(row)),
    )
    assert "silver.account every_bronze_row_accounted_for" in found


def test_a_row_with_no_bronze_origin_is_found(built):
    table = SILVER.table("silver.account")
    original = one(built.spark, f"SELECT `_record_hash` FROM {table} LIMIT 1")
    found = failing(
        built,
        lambda: sqlite(built, f"UPDATE {table} SET `_record_hash` = 'invented' WHERE `_record_hash` = '{original}'"),
        lambda: sqlite(built, f"UPDATE {table} SET `_record_hash` = '{original}' WHERE `_record_hash` = 'invented'"),
    )
    assert "silver.account every_silver_row_traces_to_bronze" in found


def test_a_broken_link_is_found(built):
    table = SILVER.table("silver.account_holder")
    original = one(built.spark, f"SELECT `customer_id` FROM {table} LIMIT 1")
    found = failing(
        built,
        lambda: sqlite(built, f"UPDATE {table} SET `customer_id` = 'CUS_NOBODY' WHERE `customer_id` = '{original}'"),
        lambda: sqlite(built, f"UPDATE {table} SET `customer_id` = '{original}' WHERE `customer_id` = 'CUS_NOBODY'"),
    )
    assert "silver.account_holder link:customer_id->silver.customer" in found


def test_a_value_that_breaks_a_design_rule_is_found(built):
    table = SILVER.table("silver.payment_transaction")
    original = one(built.spark, f"SELECT `transaction_id` FROM {table} LIMIT 1")
    where = f"WHERE `transaction_id` = '{original}'"
    amount = one(built.spark, f"SELECT `amount` FROM {table} {where}")
    found = failing(
        built,
        lambda: sqlite(built, f"UPDATE {table} SET `amount` = -5 {where}"),
        # put back the real amount: writing any other number would leave the shared data wrong
        lambda: sqlite(built, f"UPDATE {table} SET `amount` = {amount} {where}"),
    )
    assert any("check:" in f and "payment_transaction" in f for f in found)
    assert one(built.spark, f"SELECT `amount` FROM {table} {where}") == amount


def test_a_repeated_key_is_found(built):
    table = SILVER.table("silver.country")
    names = [d[0] for d in built.spark.db.execute(f'SELECT * FROM "{table}" LIMIT 1').description]
    row = built.spark.db.execute(f'SELECT * FROM "{table}" LIMIT 1').fetchone()
    marks = ", ".join("?" for _ in names)
    found = failing(
        built,
        lambda: built.spark.db.execute(f'INSERT INTO "{table}" VALUES ({marks})', tuple(row)),
        lambda: built.spark.db.execute(f'DELETE FROM "{table}" WHERE rowid = (SELECT max(rowid) FROM "{table}")'),
    )
    assert "silver.country key_unique" in found


def test_a_token_that_is_a_raw_value_is_found(built):
    table = SILVER.table("silver_restricted.customer_pii")
    customer, raw = built.run_sql(
        f"SELECT p.customer_id AS c, b.email AS e FROM {table} p JOIN {SILVER.bronze_table('customer')} b ON b.customer_id = p.customer_id LIMIT 1"
    )[0].values()
    token = one(built.spark, f"SELECT `email_token` FROM {table} WHERE `customer_id` = '{customer}'")
    found = failing(
        built,
        lambda: sqlite(built, f"UPDATE {table} SET `email_token` = '{raw}' WHERE `customer_id` = '{customer}'"),
        lambda: sqlite(built, f"UPDATE {table} SET `email_token` = '{token}' WHERE `customer_id` = '{customer}'"),
    )
    assert "silver_restricted.customer_pii token_is_not_a_raw_value:email_token" in found


def test_the_audit_chain_check_is_part_of_every_run(built):
    assert any(r.rule_id == "audit_chain_intact" and r.severity == "BLOCK" for r in built.results)


# ── Silver added in parts ──
def test_silver_built_part_by_part_ends_up_the_same_as_built_at_once(tmp_path, made, built):
    stack = Stack(tmp_path, made, parts=2)
    first = job.totals(stack.build())
    stack.more(3)
    later = job.totals(stack.build())
    restricted = sum(n for name, n in built.counts().items() if name.startswith("silver_restricted"))
    assert first["loaded"] > 0 and later["loaded"] > 0
    assert first["loaded"] + later["loaded"] == sum(built.counts().values()) - restricted
    assert stack.counts() == built.counts()
    assert checks.failed(checks.run(stack.run_sql, SILVER)) == []
    assert job.totals(stack.build())["loaded"] == 0


# ── the program that runs in Databricks ──
@pytest.fixture(scope="module")
def job_run(tmp_path_factory, made):
    stack = Stack(tmp_path_factory.mktemp("job"), made)
    args = ["--step", "silver", "--code-version", "abc1234"]
    summary = job.main(args, spark=stack.spark, key=KEY)
    small = {
        "bronze_rows": summary["bronze_rows"],
        "payments": summary["payments"],
        "silver_rows": summary["silver_rows"],
        "tables": 27,
    }
    return stack, summary, small


def test_the_job_builds_checks_and_records(job_run):
    stack, summary, _ = job_run
    assert summary["status"] == "SUCCEEDED" and summary["practice_ok"] is True
    assert summary["checks"]["failed"] == [] and summary["tables"] == 27
    assert summary["build_again_totals"]["loaded"] == 0 and summary["bronze_rows_unchanged"] is True
    assert summary["audit_events"] == 1 and summary["examples"] and summary["practice_examples"]
    run = stack.run_sql(f"SELECT * FROM {SILVER.record('pipeline_run')} WHERE `run_id` = '{summary['run_id']}'")[0]
    assert run["layer"] == "SILVER" and run["run_status"] == "SUCCEEDED" and run["rows_out"] == summary["silver_rows"]
    results = stack.run_sql(f"SELECT count(*) AS n FROM {SILVER.record('data_quality_result')} WHERE `run_id` = '{summary['run_id']}'")
    assert int(results[0]["n"]) == summary["checks"]["run"]


def test_the_job_summary_holds_no_key(job_run):
    assert KEY not in json.dumps(job_run[1], default=str)


def test_the_job_profiles_missing_values_against_what_the_design_allows(job_run):
    profile = job_run[1]["missing_values"]
    assert set(profile) == {p.full for p in contract.tables()}
    for full, facts in profile.items():
        assert set(facts["empty"]) <= set(facts["allowed"]), full  # nothing required is empty


def test_a_missing_secret_stops_before_anything_is_created(monkeypatch):
    monkeypatch.setattr(job, "read_secret", lambda *args: None)
    spark = SilverSpark(shared.ROOT)
    summary = job.main(["--step", "silver"], spark=spark)
    assert summary["status"] == "SECRET_MISSING" and launch.problems("silver", summary)
    assert not any(s.startswith(("CREATE", "INSERT")) for s in spark.statements)


def test_the_job_reads_the_key_from_the_secret_store_by_name(monkeypatch):
    asked = []
    monkeypatch.setattr(job, "read_secret", lambda spark, scope, key: asked.append((scope, key)))
    job.main(["--step", "silver", "--secret-scope", "s1", "--secret-key", "k1"], spark=SilverSpark(shared.ROOT))
    assert asked == [("s1", "k1")]


def test_the_job_stops_before_the_real_build_if_the_practice_fails(tmp_path, made, monkeypatch):
    stack = Stack(tmp_path, made)
    monkeypatch.setattr(practice, "expected", lambda: {"silver_rows": {}, "quarantine": {}, "repeats_collapsed": 0, "fixed": 0})
    summary = job.main(["--step", "silver"], spark=stack.spark, key=KEY)
    assert summary["status"] == "PRACTICE_FAILED" and "build" not in summary
    assert sum(stack.counts().values()) == 0 and launch.problems("silver", summary)


def test_a_failed_build_is_recorded_as_failed_and_raised(tmp_path, made, monkeypatch):
    stack = Stack(tmp_path, made)
    real = load.build

    def build(run_sql, places, run_id, now, feeds=None, say=lambda message: None):
        if feeds is None:  # the real build; the practice names its feeds
            raise RuntimeError("stopped")
        return real(run_sql, places, run_id, now, feeds, say)

    monkeypatch.setattr(load, "build", build)
    with pytest.raises(RuntimeError, match="stopped"):
        job.main(["--step", "silver"], spark=stack.spark, key=KEY)
    runs = stack.run_sql(f"SELECT `run_status` FROM {SILVER.record('pipeline_run')} WHERE `layer` = 'SILVER'")
    assert [r["run_status"] for r in runs] == ["FAILED"]
    assert bronze_audit.verify(stack.run_sql, SILVER, STREAM) == (1, 0)


def test_the_job_passes_its_own_pass_marks(job_run, monkeypatch):
    _, summary, small = job_run
    monkeypatch.setitem(STEPS, "silver", small)
    assert launch.problems("silver", summary) == []
    assert launch.problems("silver", summary, final=False) == []


@pytest.mark.parametrize(
    "key, value",
    [
        ("status", "CHECKS_FAILED"),
        ("status", "PRACTICE_FAILED"),
        ("practice_ok", False),
        ("practice_ok", "missing"),
        ("build_again_totals", {"loaded": 1, "newly_quarantined": 0, "fixed": 0}),
        ("build_again_totals", "missing"),
        ("build_totals", {"rejected_by_rule": {"TYPE_CAST:amount": 1}, "repeats_collapsed": 0}),
        ("build_totals", "missing"),
        ("quarantine_held", 3),
        ("tables", 26),
        ("silver_rows", 1),
        ("silver_rows", "missing"),
        ("bronze_rows", 1),
        ("payments", 1),
        ("rows_by_table", "missing"),
        ("checks", {"run": 10, "failed": ["BLOCK x key_unique: 1 of 1"]}),
        ("checks", {"run": 0, "failed": []}),
        ("checks", "missing"),
        ("bronze_rows_unchanged", False),
        ("bronze_rows_unchanged", "missing"),
        ("audit_events", 0),
        ("examples", []),
    ],
)
def test_a_bad_or_missing_result_is_not_a_success(job_run, monkeypatch, key, value):
    _, summary, small = job_run
    monkeypatch.setitem(STEPS, "silver", small)
    changed = dict(summary)
    if value == "missing":
        del changed[key]
    else:
        changed[key] = value
    assert launch.problems("silver", changed)


# ── the launcher ──
@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def forbidden_client():
    raise AssertionError("a Databricks client was created")


def test_showing_the_plan_uses_no_network_and_no_secret(no_network, capsys):
    assert launch.main(["show"], client_factory=forbidden_client) == 0
    assert "silver/job.py" in capsys.readouterr().out


def test_nothing_happens_without_the_confirmation_flag(no_network, tmp_path, capsys):
    record = tmp_path / "runs.json"
    assert launch.main(["run", "--step", "silver"], client_factory=forbidden_client, record=record) == 2
    assert "Nothing was done" in capsys.readouterr().out and not record.exists()


def test_the_run_request_is_one_time_names_the_secret_but_never_holds_it():
    body = launch.run_request("/Workspace/x", "silver", "abc", 1, "standard")
    task = body["tasks"][0]
    assert task["max_retries"] == 0 and task["disable_auto_optimization"] is True
    assert task["spark_python_task"]["python_file"] == "/Workspace/x/aml_platform/silver/job.py"
    assert task["spark_python_task"]["parameters"] == [
        "--root", "/Workspace/x", "--step", "silver", "--code-version", "abc",
        "--secret-scope", "aml_platform", "--secret-key", "token_key",
    ]
    assert "schedule" not in json.dumps(body) and body["timeout_seconds"] == 3600
    assert launch.TIMEOUT_SECONDS < shared.POLL_SECONDS * launch.POLLS  # still watched to the end
    assert "aml_platform/silver/job.py" in shared.files_to_upload()


def test_silver_keeps_its_own_record_of_runs():
    assert launch.RECORD.name == "databricks_silver_runs.json"
    assert launch.RECORD != shared.RECORD


class FakeDatabricks:
    def __init__(self, log="", state=("TERMINATED", "SUCCESS", ""), secrets=("token_key",)):
        self.log, self.state, self.secrets, self.requests = log, state, secrets, []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, method, path, **kwargs):
        self.requests.append((method, path, kwargs))
        body = {}
        if path.endswith("/Me"):
            body = {"userName": "someone@example.com"}
        elif path.endswith("/secrets/list"):
            body = {"secrets": [{"key": k} for k in self.secrets]}
        elif path.endswith("/submit"):
            body = {"run_id": 11}
        elif path.endswith("/runs/get"):
            life, result, message = self.state
            body = {"state": {"life_cycle_state": life, "result_state": result, "state_message": message}, "tasks": [{"run_id": 22}]}
        elif path.endswith("/get-output"):
            body = {"logs": self.log}
        return type("Answer", (), {"status_code": 200, "json": lambda self: body})()

    def count(self, ending):
        return sum(path.endswith(ending) for _, path, _ in self.requests)


def bronze_record(tmp_path, outcome="succeeded"):
    path = tmp_path / "bronze.json"
    path.write_text(json.dumps([{"step": "verify", "outcome": outcome}]), encoding="utf-8")
    return path


def go(tmp_path, client, bronze=None):
    return launch.main(
        ["run", "--step", "silver", "--yes-use-databricks"],
        client_factory=lambda: client,
        record=tmp_path / "runs.json",
        bronze_record=bronze or bronze_record(tmp_path),
        sleep=lambda seconds: None,
    )


def log_of(summary) -> str:
    return f"AML_SUMMARY_BEGIN\n{json.dumps(summary, default=str)}\nAML_SUMMARY_END"


def test_a_good_run_is_submitted_once_and_recorded(tmp_path, job_run, monkeypatch, capsys):
    monkeypatch.setitem(STEPS, "silver", job_run[2])
    client = FakeDatabricks(log=log_of(job_run[1]))
    assert go(tmp_path, client) == 0
    assert client.count("/submit") == 1 and client.count("/secrets/list") == 1
    (saved,) = shared.read_record(tmp_path / "runs.json")
    assert (saved["step"], saved["outcome"]) == ("silver", "succeeded")
    asked = [k for _, p, k in client.requests if p.endswith("/secrets/list")]
    assert asked == [{"params": {"scope": "aml_platform"}}]  # names only; no value is ever requested
    assert not any(p.endswith("/secrets/get") for _, p, _ in client.requests)
    assert "someone@example.com" not in capsys.readouterr().out


def test_a_missing_secret_stops_the_launcher_before_a_run_is_started(tmp_path, capsys):
    client = FakeDatabricks(secrets=())
    assert go(tmp_path, client) == 2
    assert client.count("/submit") == 0 and client.count("/import") == 0
    assert "token_key" in capsys.readouterr().out


def test_silver_does_not_start_until_bronze_has_passed_its_check(tmp_path):
    client = FakeDatabricks()
    assert go(tmp_path, client, bronze_record(tmp_path, "checks_failed")) == 2
    assert client.requests == []


def test_a_run_with_failed_checks_blocks_the_next_one(tmp_path, job_run, monkeypatch):
    monkeypatch.setitem(STEPS, "silver", job_run[2])
    bad = {**job_run[1], "silver_rows": 1}
    assert go(tmp_path, FakeDatabricks(log=log_of(bad))) == 1
    second = FakeDatabricks()
    assert go(tmp_path, second) == 2 and second.requests == []


def test_a_step_that_already_succeeded_is_not_started_again(tmp_path):
    shared.save_record(tmp_path / "runs.json", [{"step": "silver", "outcome": "succeeded"}])
    second = FakeDatabricks()
    assert go(tmp_path, second) == 2 and second.requests == []


def test_after_two_failed_runs_no_third_starts(tmp_path):
    shared.save_record(tmp_path / "runs.json", [{"step": "silver", "outcome": "failed"}] * 2)
    third = FakeDatabricks()
    assert go(tmp_path, third) == 2 and third.requests == []


def test_the_launcher_watches_a_silver_run_longer_than_other_runs(tmp_path):
    client = FakeDatabricks(state=("RUNNING", None, ""))
    assert go(tmp_path, client) == 1
    assert client.count("/runs/get") == launch.POLLS > shared.MAX_POLLS
    assert shared.read_record(tmp_path / "runs.json")[0]["outcome"] == "unknown"


# ── Databricks workers do not have our code (the first run failed on this) ──
WORKER = """
import pickle, sys
with open(sys.argv[1], "rb") as handle:
    found = pickle.load(handle)
try:
    import aml_platform
    sys.exit("the worker must not have our code")
except ModuleNotFoundError:
    pass
f = {name: function for name, function, _ in found}
print(f["silver_text"]("  a "), f["silver_dec_18_2"]("12.50"), f["silver_date"]("2026-02-28"),
      f["silver_ts"]("2026-06-18T08:28:40+02:00"), f["silver_int"]("7"), f["silver_bool"]("TRUE"),
      f["silver_code"](" usd "), f["silver_ts_naive"]("2026-06-18 01:00:00"), len(f["silver_token"]("x", "email")))
"""


class Registered:
    """Stands in for a session: keeps what was registered."""

    def __init__(self):
        self.found = []
        self.udf = self

    def register(self, name, function, kind):
        self.found.append((name, function, kind))


def on_a_worker(tmp_path, pickler) -> subprocess.CompletedProcess:
    """Registers the functions, sends them to a separate Python that cannot see our code, and runs them."""
    cloudpickle = pytest.importorskip("cloudpickle")
    session = Registered()
    transform.register(session, KEY, cloudpickle if pickler else None)
    try:
        (tmp_path / "functions.pkl").write_bytes(cloudpickle.dumps(session.found))
    finally:
        if pickler:
            cloudpickle.unregister_pickle_by_value(transform)
    (tmp_path / "worker.py").write_text(WORKER, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-I", "worker.py", "functions.pkl"], cwd=tmp_path, capture_output=True, text=True, check=False
    )


def test_the_functions_run_on_a_worker_that_does_not_have_our_code(tmp_path):
    done = on_a_worker(tmp_path, pickler=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["a", "12.50", "2026-02-28", "2026-06-18", "06:28:40+00:00", "7", "True", "USD", "True", "64"]


def test_sent_by_name_the_functions_fail_on_a_worker_as_the_first_run_did(tmp_path):
    done = on_a_worker(tmp_path, pickler=False)
    assert done.returncode != 0 and "No module named 'aml_platform'" in done.stderr


def test_in_databricks_the_job_sends_the_functions_whole(monkeypatch):
    sent = []
    monkeypatch.setattr(transform, "worker_pickler", lambda: type("P", (), {"register_pickle_by_value": staticmethod(sent.append)})())
    monkeypatch.setattr(job, "check_workers", lambda run_sql: (_ for _ in ()).throw(RuntimeError("stop here")))
    with pytest.raises(RuntimeError, match="stop here"):
        job.main(["--step", "silver"], spark=SilverSpark(shared.ROOT), key=KEY)
    assert sent == [transform]


def test_workers_that_answer_wrongly_stop_the_job_before_anything_is_created(monkeypatch):
    monkeypatch.setattr(transform, "text", lambda value: "zz")
    spark = SilverSpark(shared.ROOT)
    with pytest.raises(RuntimeError, match="workers"):
        job.main(["--step", "silver"], spark=spark, key=KEY)
    assert not any(s.startswith(("CREATE SCHEMA", "CREATE TABLE", "INSERT")) for s in spark.statements)


def test_a_unit_with_nothing_new_and_nothing_waiting_asks_few_questions(built):
    before = len(built.spark.statements)
    outcome = load.build_unit(built.run_sql, SILVER, contract.unit("payment_transaction"), "SLV_FEW", NOW)
    asked = built.spark.statements[before:]
    assert outcome["bronze_rows_seen"] == 0 and outcome["loaded"] == 0 and outcome["by_rule"] == {}
    assert len([s for s in asked if not s.startswith("CREATE OR REPLACE TEMP VIEW")]) == 2
    assert not any(s.startswith("INSERT") for s in asked)


# ── every Silver value against its Bronze text (D-104) ──
def changed_values(spark, run_sql, table: str, setting: str, where: str) -> list[str]:
    """Changes one practice Silver value and runs the value check. Output: the rules that failed."""
    sql_table = PRACTICE.table(table)
    spark.db.execute(spark._translate(f"UPDATE {sql_table} SET {setting} WHERE {where}"))
    return sorted(
        f"{r.table} {r.rule_id}" for r in values.run(run_sql, PRACTICE, practice.FEEDS) if not r.passed
    )


def test_the_value_comparison_counts_exactly_the_planted_differences():
    proof = values.proof(runner(SilverSpark(shared.ROOT)))
    assert proof["ok"] is True and proof["found"] == proof["expected"]
    assert sum(proof["expected"].values()) > 8


def test_the_proof_fails_when_the_comparison_cannot_see_differences(monkeypatch):
    monkeypatch.setattr(values, "differs", lambda wanted, found: "1 = 0")
    assert values.proof(runner(SilverSpark(shared.ROOT)))["ok"] is False


def test_the_proof_fails_when_token_clashes_are_not_counted(monkeypatch):
    monkeypatch.setattr(values, "mapping_query", lambda pairs: "SELECT 1 AS pairs, 0 AS clashes")
    assert values.proof(runner(SilverSpark(shared.ROOT)))["ok"] is False


def test_the_value_check_raises_no_false_alarm_on_values_silver_really_changed(practiced):
    results = values.run(practiced[1], PRACTICE, practice.FEEDS)
    assert checks.failed(results) == [] and values.rows_compared(results) > 20


@pytest.mark.parametrize(
    "table, setting, where, rule",
    [
        ("silver.payment_transaction", "`amount` = 999", "`transaction_id` = 'TXN-1'", "value:amount"),
        ("silver.payment_transaction", "`amount_usd` = 1", "`transaction_id` = 'TXN-1'", "value:amount_usd"),
        ("silver.payment_transaction", "`fx_rate_date` = '2026-06-11'", "`transaction_id` = 'TXN-3'", "value:fx_rate_date"),
        ("silver.payment_transaction", "`event_ts` = '2026-06-12 11:00:00'", "`transaction_id` = 'TXN-2'", "value:event_ts"),
        ("silver.payment_transaction", "`event_date` = '2026-06-12'", "`transaction_id` = 'TXN-13'", "value:event_date"),
        ("silver.payment_transaction", "`currency_code` = 'GBP'", "`transaction_id` = 'TXN-1'", "value:currency_code"),
        ("silver.payment_transaction", "`reference_text` = 'added'", "`transaction_id` = 'TXN-1'", "value:reference_text"),
        ("silver.payment_transaction", "`originator_account_id` = 'ACC-2'", "`transaction_id` = 'TXN-1'", "value:originator_account_id"),
        ("silver.payment_transaction", "`_record_hash` = 'elsewhere'", "`transaction_id` = 'TXN-1'", "row_has_its_bronze_row"),
        ("silver.account", "`opened_date` = '2020-01-02'", "`account_id` = 'ACC-1'", "value:opened_date"),
        ("silver.account", "`account_type` = 'SAVINGS'", "`account_id` = 'ACC-1'", "value:account_type"),
        ("silver.country", "`country_name` = 'Other'", "`country_code` = 'US'", "value:country_name"),
        ("silver.fx_rate", "`rate` = 1.26", "`from_currency` = 'GBP' AND `rate_date` = '2026-06-10'", "value:rate"),
        ("silver.customer", "`address_token` = NULL", "`customer_id` = 'CUS-1'", "empty_matches:address_token"),
        ("silver_restricted.customer_pii", "`email_token` = NULL", "`customer_id` = 'CUS-1'", "empty_matches:email_token"),
        ("silver_restricted.customer_pii", "`full_name` = 'Someone Else'", "`customer_id` = 'CUS-1'", "value:full_name"),
        ("silver_restricted.customer_pii", "`date_of_birth` = '1990-05-06'", "`customer_id` = 'CUS-1'", "value:date_of_birth"),
    ],
)
def test_a_wrong_silver_value_is_found(table, setting, where, rule):
    spark, run_sql = fresh()
    assert practice.self_test(spark, run_sql, PRACTICE, "SLV", NOW)["ok"]
    assert f"{table} {rule}" in changed_values(spark, run_sql, table, setting, where)


def test_one_token_standing_for_two_originals_is_found(built):
    table = SILVER.table("silver_restricted.customer_pii")
    two = built.run_sql(f"SELECT `customer_id` AS c, `email_token` AS t FROM {table} ORDER BY `customer_id` LIMIT 2")
    mine, theirs = two[0], two[1]
    sqlite(built, f"UPDATE {table} SET `email_token` = '{theirs['t']}' WHERE `customer_id` = '{mine['c']}'")
    try:
        failed = [r.rule_id for r in values.token_mapping(built.run_sql, SILVER) if not r.passed]
    finally:
        sqlite(built, f"UPDATE {table} SET `email_token` = '{mine['t']}' WHERE `customer_id` = '{mine['c']}'")
    assert failed == ["token_mapping:email"]


def test_every_value_of_the_real_shaped_data_matches_its_bronze_text(built):
    results = values.run(built.run_sql, SILVER)
    assert checks.failed(results) == []
    assert values.rows_compared(results) == sum(built.counts().values())
    assert len({r.table for r in results if r.rule_id == "row_has_its_bronze_row"}) == 27


def test_the_value_check_uses_none_of_silvers_own_functions_and_needs_no_key(built):
    before = len(built.spark.statements)
    values.run(built.run_sql, SILVER)
    asked = " ".join(built.spark.statements[before:])
    assert not re.search(r"silver_(text|code|date|int|bool|ts|ts_naive|token|dec_\d+_\d+)\(", asked)
    assert KEY not in asked


def test_every_column_with_a_source_has_a_value_rule():
    for unit in contract.units():
        for part in unit.parts:
            ruled = {rule.split(":", 1)[1] for rule, _ in values.conditions(unit.feed, part) if ":" in rule}
            assert ruled == {c.name for c in part.columns}, part.full


@pytest.fixture(scope="module")
def verified(job_run):
    """The check-only step run on the stand-in that the build step filled."""
    stack = job_run[0]
    before = len(stack.spark.statements)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(job, "read_secret", lambda *args: (_ for _ in ()).throw(AssertionError("secret asked")))
        summary = job.main(["--step", "verify", "--code-version", "abc1234"], spark=stack.spark)
    wanted = {"silver_rows": summary["silver_rows"], "tables": 27, "after": "silver"}
    return stack, summary, wanted, stack.spark.statements[before:]


def test_the_check_only_step_compares_every_row_and_loads_nothing(verified, monkeypatch):
    _, summary, wanted, asked = verified
    monkeypatch.setitem(STEPS, "verify", wanted)
    assert launch.problems("verify", summary) == []
    assert summary["status"] == "SUCCEEDED" and summary["differences"] == []
    assert summary["rows_compared"] == summary["silver_rows"] > 0
    assert summary["silver_rows_unchanged"] is True and summary["bronze_rows_unchanged"] is True
    written = {re.match(r"INSERT INTO (\S+)", s)[1] for s in asked if s.startswith("INSERT INTO")}
    assert written == {SILVER.record("data_quality_result"), SILVER.record("pipeline_run"), SILVER.events}
    assert not any(s.startswith(("UPDATE", "DELETE", "CREATE TABLE")) for s in asked)


def test_the_check_only_step_records_itself(verified):
    stack, summary = verified[0], verified[1]
    run = stack.run_sql(f"SELECT * FROM {SILVER.record('pipeline_run')} WHERE `run_id` = '{summary['run_id']}'")[0]
    assert (run["pipeline_name"], run["run_status"], run["rows_out"]) == ("silver_verification", "SUCCEEDED", 0)
    assert run["rows_in"] == summary["rows_compared"]
    saved = stack.run_sql(f"SELECT count(*) AS n FROM {SILVER.record('data_quality_result')} WHERE `run_id` = '{summary['run_id']}'")
    assert int(saved[0]["n"]) == summary["value_rules"] + summary["checks"]["run"]


def test_a_changed_value_makes_the_check_only_step_fail(verified, monkeypatch):
    stack, _, wanted, _ = verified
    monkeypatch.setitem(STEPS, "verify", wanted)
    table = SILVER.table("silver.account")
    first = stack.run_sql(f"SELECT `account_id` AS a, `account_type` AS t FROM {table} LIMIT 1")[0]
    other = "SAVINGS" if first["t"] != "SAVINGS" else "CHECKING"
    sqlite(stack, f"UPDATE {table} SET `account_type` = '{other}' WHERE `account_id` = '{first['a']}'")
    try:
        summary = job.main(["--step", "verify"], spark=stack.spark)
    finally:
        sqlite(stack, f"UPDATE {table} SET `account_type` = '{first['t']}' WHERE `account_id` = '{first['a']}'")
    assert summary["status"] == "CHECKS_FAILED" and any("value:account_type" in line for line in summary["differences"])
    assert launch.problems("verify", summary)


@pytest.mark.parametrize("broken, status", [("proof", "PROOF_FAILED"), ("run", "PRACTICE_FAILED")])
def test_the_check_only_step_stops_before_the_real_tables_if_the_comparison_is_not_trustworthy(verified, monkeypatch, broken, status):
    stack = verified[0]
    if broken == "proof":
        monkeypatch.setattr(values, "proof", lambda run_sql: {"ok": False, "found": {}})
    else:
        monkeypatch.setattr(values, "run", lambda *args: [checks.Result("silver_test.account", "value:x", 3, 1)])
    before = len(stack.spark.statements)
    summary = job.main(["--step", "verify"], spark=stack.spark)
    assert summary["status"] == status and launch.problems("verify", summary)
    assert not any(s.startswith("INSERT") for s in stack.spark.statements[before:])


@pytest.mark.parametrize(
    "key, value",
    [
        ("status", "CHECKS_FAILED"),
        ("proof_ok", "missing"),
        ("practice_rows_compared", 0),
        ("practice_differences", ["BLOCK x"]),
        ("practice_differences", "missing"),
        ("rows_compared", 1),
        ("silver_rows", 1),
        ("tables", 26),
        ("value_rules", 0),
        ("differences", ["BLOCK silver.account value:account_type: 1 of 3"]),
        ("differences", "missing"),
        ("checks", {"run": 388, "failed": ["BLOCK x"]}),
        ("checks", "missing"),
        ("bronze_rows_unchanged", False),
        ("silver_rows_unchanged", "missing"),
        ("audit_events", 0),
    ],
)
def test_a_bad_or_missing_check_result_is_not_a_success(verified, monkeypatch, key, value):
    _, summary, wanted, _ = verified
    monkeypatch.setitem(STEPS, "verify", wanted)
    changed = dict(summary)
    if value == "missing":
        del changed[key]
    else:
        changed[key] = value
    assert launch.problems("verify", changed)


def go_verify(tmp_path, client, silver_outcome="succeeded"):
    shared.save_record(tmp_path / "runs.json", [{"step": "silver", "outcome": silver_outcome}])
    return launch.main(
        ["run", "--step", "verify", "--yes-use-databricks"],
        client_factory=lambda: client,
        record=tmp_path / "runs.json",
        bronze_record=bronze_record(tmp_path),
        sleep=lambda seconds: None,
    )


def test_the_check_only_run_asks_for_no_secret(tmp_path, verified, monkeypatch):
    monkeypatch.setitem(STEPS, "verify", verified[2])
    client = FakeDatabricks(log=log_of(verified[1]), secrets=())
    assert go_verify(tmp_path, client) == 0
    assert client.count("/secrets/list") == 0 and client.count("/submit") == 1
    assert [r["outcome"] for r in shared.read_record(tmp_path / "runs.json")] == ["succeeded", "succeeded"]


def test_the_check_only_run_waits_for_a_successful_build(tmp_path):
    client = FakeDatabricks()
    assert go_verify(tmp_path, client, "failed") == 2
    assert client.requests == []


def test_the_check_only_run_request_names_its_step():
    body = launch.run_request("/Workspace/x", "verify", "abc", 1, "standard")
    assert body["tasks"][0]["spark_python_task"]["parameters"][2:4] == ["--step", "verify"]
    assert body["run_name"] == "aml-platform-verify"
    assert len(body["idempotency_token"]) <= 64

