"""The Gold layer, run in a stand-in that executes its SQL in SQLite (aml_platform/gold/local.py).

These show the program's own logic: the hand-worked practice values, that no fact uses the future,
that every check can fail, what Gold may read, and the job and launcher. They cannot show that real
Spark accepts any statement (aml_platform/gold/spark_local.py does that, in its own environment) or
anything about Delta or Databricks.
"""

import json
import re
import shutil
import socket
from datetime import date

import pytest

from aml_platform import model
from aml_platform.bronze import Places as BronzePlaces
from aml_platform.bronze import audit as bronze_audit
from aml_platform.bronze import loader, release
from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.cloud import launch as shared
from aml_platform.generator import writer
from aml_platform.generator.config import HALF_PART
from aml_platform.gold import (
    FORBIDDEN_COLUMNS,
    SENSITIVE_COLUMNS,
    SENSITIVE_TABLES,
    SILVER_READ,
    STEPS,
    STREAM,
    Places,
    activity,
    analytics,
    checks,
    features,
    indicators,
    job,
    launch,
    load,
    local,
    practice,
    profiles,
    reference,
    reference_b,
    schema,
    spark_local,
    spec,
    tables,
)
from aml_platform.gold.local import GoldSpark
from aml_platform.silver import Places as SilverPlaces
from aml_platform.silver import job as silver_job
from aml_platform.silver import tables as silver_tables
from aml_platform.silver import transform

CATALOG = DATASETS["normal"]["catalog"]
GOLD = Places(CATALOG)
PRACTICE = Places.practice(CATALOG)
KEY = "unit-test-key-not-a-secret"
NOW = "2026-12-03T10:00:00Z"


def runner(spark):
    """Output: the SQL runner of a stand-in session."""
    return cloud_job.sql_runner(spark)


def practised(folder):
    """Builds the practice world in a new stand-in. Output: (session, the practice's verdict)."""
    spark = GoldSpark(folder)
    tables.provision(runner(spark), PRACTICE, practice.SILVER)
    return spark, practice.self_test(spark, runner(spark), PRACTICE, "GLD_T", NOW)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """The practice world built once and saved, so tests that damage it start from a clean copy."""
    folder = tmp_path_factory.mktemp("practice")
    spark, verdict = practised(folder)
    local.save(spark, folder)
    return folder, spark, verdict


@pytest.fixture
def copy(world, tmp_path):
    """A private copy of the built practice world: (session, SQL runner, build number)."""
    spark = GoldSpark(tmp_path)
    local.restore(spark, world[0])
    return spark, runner(spark), world[2]["build"]["build"]


def named(places, table):
    """Output: a Gold table's name as the stand-in stores it."""
    return f'"{places.table(table)}"'


def failures(results):
    """Output: the table and rule of every check that did not pass."""
    return {(r.table.rsplit(".", 1)[-1], r.rule_id) for r in results if not r.passed}


# ── the stand-in's own functions ──
def test_the_stand_in_date_functions_behave_like_sparks():
    assert local.datediff("2026-05-03", "2026-05-01") == 2 and local.datediff(None, "2026-05-01") is None
    assert local.last_day("2026-02-10") == "2026-02-28" and local.last_day("2024-02-10") == "2024-02-29"
    assert local.last_day("2026-12-31") == "2026-12-31" and local.last_day(None) is None
    assert local.greatest("a", None, "b") == "b" and local.least(None, "b", "a") == "a"
    assert local.greatest(None, None) is None and local.least(None) is None
    assert local.unix_timestamp("1970-01-01 00:01:00") == 60 and local.unix_timestamp(None) is None


def test_the_stand_in_median_is_the_middle_value_and_ignores_empty_ones():
    found = local.Median()
    for value in (4, None, 1, 10, 2):
        found.step(value)
    assert found.finalize() == 3.0 and local.Median().finalize() is None


def test_a_saved_stand_in_can_be_loaded_again(world, tmp_path):
    spark = GoldSpark(tmp_path)
    local.restore(spark, world[0])
    count = f"SELECT count(*) AS n FROM {PRACTICE.table('account_activity')}"
    assert runner(spark)(count) == runner(world[1])(count)
    assert spark.columns == world[1].columns and spark.rules == world[1].rules


def test_saving_never_overwrites_and_loading_needs_a_saved_file(world, tmp_path):
    with pytest.raises(RuntimeError, match="already exists"):
        local.save(world[1], world[0])
    with pytest.raises(RuntimeError, match="not there"):
        local.restore(GoldSpark(tmp_path), tmp_path)


def test_the_rehearsal_refuses_an_existing_folder(tmp_path):
    with pytest.raises(RuntimeError, match="already exists"):
        local.rehearse(tmp_path, data=tmp_path)


# ── the practice world: hand-worked values and the traps for using the future ──
def test_the_practice_world_gives_every_hand_worked_value(world):
    verdict = world[2]
    assert verdict["wrong"] == [] and verdict["ok"] is True
    assert verdict["again_adds_nothing"] is True and verdict["cut_off_rows"] > 0
    assert verdict["checks_failed"] == []


def test_the_hand_worked_values_cover_the_three_traps():
    by_hand = {(subject, day, column): value for _, subject, day, column, value in practice.expected()}
    # a payment recorded a day late, one reversed three days later, and a KYC fact that changed later
    assert by_hand[("A1", "2026-05-02", "outflow_usd_30d")] == 3000
    assert by_hand[("A1", "2026-05-03", "outflow_usd_30d")] == 4000
    assert by_hand[("A2", "2026-05-06", "inflow_usd_30d")] == 3000
    assert by_hand[("A2", "2026-05-09", "inflow_usd_30d")] == 1000
    assert by_hand[("A1", "2026-05-01", "inflow_vs_expected_ratio")] == 8.0


def test_the_practice_can_be_run_again_after_a_stopped_run(copy):
    spark, run_sql, _ = copy
    again = practice.self_test(spark, run_sql, PRACTICE, "GLD_T2", NOW)
    assert again["ok"] is True and again["build"]["kind"] == "done"


def practice_with(tmp_path):
    """Output: the verdict of a practice built from the code as it is now."""
    return practised(tmp_path)[1]


def test_counting_a_payment_before_it_was_recorded_fails_the_practice(tmp_path, monkeypatch):
    real = features.usable
    monkeypatch.setattr(features, "usable", lambda: real().replace("a.`recorded_date` <=", "a.`event_date` <="))
    verdict = practice_with(tmp_path)
    assert verdict["ok"] is False and verdict["wrong"]


def test_using_the_latest_status_for_reversals_fails_the_practice(tmp_path, monkeypatch):
    real = features.usable
    monkeypatch.setattr(features, "usable", lambda: real() + " AND a.`transaction_status` <> 'REVERSED'")
    assert practice_with(tmp_path)["ok"] is False


def test_forgetting_reversals_fails_the_practice(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "usable", lambda: "a.`recorded_date` <= k.`as_of_date` AND NOT a.`is_reversal`")
    assert practice_with(tmp_path)["ok"] is False


def test_using_a_later_kyc_fact_fails_the_practice(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "valid", lambda alias, day: f"{alias}.`valid_to` IS NULL")
    assert practice_with(tmp_path)["ok"] is False


def test_a_circle_known_too_early_fails_the_practice(tmp_path, monkeypatch):
    real = activity.circles
    monkeypatch.setattr(activity, "circles", lambda steps: real(steps).replace("min(greatest(", "min(least("))
    assert practice_with(tmp_path)["ok"] is False


def test_a_build_that_used_the_future_is_caught_by_rebuilding_without_it(copy):
    _, run_sql, build = copy
    spark = copy[0]
    day = "2026-05-02"
    spark.db.execute(
        f"UPDATE {named(PRACTICE, 'account_window')} SET out_usd_30d = out_usd_30d + 1000 "
        f"WHERE as_of_date = '{day}' AND account_id = 'A1'"
    )
    assert ("account_window", f"same_without_the_future:{day}") in failures(checks.cut_off(run_sql, PRACTICE, build, day))


def test_the_proof_day_is_a_month_end_of_the_build(copy):
    _, run_sql, build = copy
    assert checks.proof_day(run_sql, PRACTICE, build) == "2026-05-31"


def test_cutting_silver_still_refuses_a_table_gold_may_not_read():
    cut = checks.CutPlaces(CATALOG)
    assert cut.silver_table("customer") == "gold_cut_customer"
    assert cut.table("account_activity") == "gold_cut_activity" and cut.table("account_window") == GOLD.table("account_window")
    with pytest.raises(KeyError):
        cut.silver_table("customer_pii")


def test_every_table_that_has_a_day_is_cut_in_the_proof():
    dated = {
        "payment_transaction", "digital_session", "account", "account_holder", "customer", "kyc_profile",
        "business", "business_ownership", "counterparty", "crypto_event", "alert_history",
        "investigation_case_history", "trade_invoice", "shipment", "fx_rate",
    }
    assert set(checks.CUTS) == dated and dated <= set(SILVER_READ)
    assert set(checks.LATER) <= dated


def test_every_silver_table_gold_reads_is_either_rebuilt_by_date_or_listed_as_not_rebuildable_with_a_reason():
    assert set(SILVER_READ) == set(checks.CUTS) | set(checks.NOT_CUT) and not set(checks.CUTS) & set(checks.NOT_CUT)
    assert all(reason for reason in checks.NOT_CUT.values())
    assert set(checks.CURRENT_STATE) <= set(checks.CUTS)


def test_the_cut_blanks_what_was_not_yet_known_and_leaves_out_forbidden_columns():
    alert = checks.cut_view(PRACTICE, "alert_history", "2026-05-31")
    for column in ("closed_date", "outcome", "case_id"):
        assert f"CASE WHEN `closed_date` <= '2026-05-31' THEN `{column}` END AS `{column}`" in alert
    assert "`raised_date` <= '2026-05-31'" in alert
    for name in SILVER_READ:
        view = checks.cut_view(PRACTICE, name, "2026-05-31")
        assert not any(f"`{column}`" in view for column in FORBIDDEN_COLUMNS), name


def test_the_proof_rebuilds_the_totals_and_every_stage_b_table():
    stage_b = {t.name for t in schema.stage_b_tables()}
    assert set(checks.PROVEN) == {"account_window", "customer_window"} | stage_b and len(stage_b) == 9


@pytest.mark.parametrize(
    "table, change",
    [
        ("customer_window", "SET tx_count_1d = tx_count_1d + 1"),
        ("transaction_indicator", "SET earlier_payments_90d = earlier_payments_90d + 1"),
        ("account_profile", "SET alerts_to_date = alerts_to_date + 1"),
        ("customer_profile", "SET tenure_days = tenure_days + 1"),
        ("counterparty_profile", "SET days_known = days_known + 1"),
        ("business_profile", "SET age_days = age_days + 1"),
        ("typology_indicator", "SET invoices_90d = invoices_90d + 1"),
        ("alert_analytics", "SET customers_to_date = customers_to_date + 1"),
        ("investigation_analytics", "SET accounts_to_date = accounts_to_date + 1"),
        ("customer_sensitive_profile", "SET declared_annual_income_usd = 1"),
    ],
)
def test_rebuilding_without_the_future_catches_a_changed_value_in_each_table(copy, table, change):
    spark, run_sql, build = copy
    day = "2026-05-31"
    spark.db.execute(f"UPDATE {named(PRACTICE, table)} {change} WHERE as_of_date = '{day}'")
    assert (table, f"same_without_the_future:{day}") in failures(checks.cut_off(run_sql, PRACTICE, build, day))


def test_a_table_with_nothing_stored_for_a_day_is_not_rebuilt_but_still_listed(copy):
    spark, run_sql, build = copy
    spark.statements.clear()
    results = checks.cut_off(run_sql, PRACTICE, build, "2026-05-02")  # not a month end: no profiles
    looked = {r.table.rsplit(".", 1)[-1]: r.rows_checked for r in results}
    assert set(looked) == set(checks.PROVEN)
    assert looked["account_profile"] == 0 and looked["account_window"] > 0 and looked["transaction_indicator"] > 0
    assert not any("VIEW gold_account_profile_new " in s for s in spark.statements)


# ── stage 5B and late payments: results and facts that arrive later stay unknown until then ──
def test_a_payment_recorded_days_late_never_changes_an_earlier_day(tmp_path, monkeypatch):
    real = activity.used_days
    known_always = lambda place, condition: real(place, condition).replace("min(`recorded_date`) AS", "'1900-01-01' AS")
    monkeypatch.setattr(activity, "used_days", known_always)
    verdict = practice_with(tmp_path)
    assert verdict["ok"] is False
    assert any("A3 2026-05-12 new_cash_places_30d: expected 2, found 1" in line for line in verdict["wrong"])
    assert any("Q02|A3" in line and "is_new_cash_place" in line for line in verdict["wrong"])


def test_a_quiet_spell_is_judged_as_known_when_the_payment_was_recorded(tmp_path, monkeypatch):
    real = practice.rows
    deposit = {"beneficiary_account_id": "A4", "location_id": "L1", "originator_country_code": None}

    def with_a_late_one():
        """Output: the practice rows, a deposit long before and one between recorded very late."""
        found = real()
        found["payment_transaction"] += [
            practice._pay("Z1", "2026-02-01", "09:00:00", "CASH_DEPOSIT", "10.00", **deposit),
            practice._pay("Z2", "2026-04-01", "09:00:00", "CASH_DEPOSIT", "10.00", posted="2026-05-08 09:00:00", **deposit),
        ]
        return found

    monkeypatch.setattr(practice, "rows", with_a_late_one)
    spark = GoldSpark(tmp_path)
    run_sql = runner(spark)
    tables.provision(run_sql, PRACTICE, practice.SILVER)
    practice.insert_rows(spark, run_sql, PRACTICE)
    build = load.build(spark, run_sql, PRACTICE, "GLD_LATE", NOW)["build"]
    # on 7 May the April deposit was not yet known: 94 quiet days since February, not 35
    quiet = run_sql(
        f"SELECT `quiet_days_before` AS n FROM {PRACTICE.table('account_activity')} "
        "WHERE `transaction_id` = 'P09' AND `account_id` = 'A4'"
    )
    assert int(quiet[0]["n"]) == 94
    results, examples = job.recalculate(run_sql, PRACTICE, build)
    assert examples == [] and failures(results) == set()
    assert failures(checks.cut_off(run_sql, PRACTICE, build, "2026-05-07")) == set()


# ── C-090 / D-159: a payment behind an alert counts only from the day it was recorded ──
REAL_PRACTICE_ROWS = practice.rows


def with_alerted_late_payments():
    """Output: the practice rows plus one alert (raised 29 May) behind three wires to CP1: Z1 happened on
    25 May but was recorded 2 June (the exact fault found on dataset B), Z2 was recorded on the 31 May
    month end itself, and Z3 one day after it.
    """
    found = REAL_PRACTICE_ROWS()
    wire = {"originator_account_id": "A1", "beneficiary_counterparty_id": "CP1", "beneficiary_country_code": "XX"}
    found["payment_transaction"] += [
        practice._pay("Z1", "2026-05-25", "09:00:00", "WIRE", "1546.66", posted="2026-06-02 09:31:29", **wire),
        practice._pay("Z2", "2026-05-30", "09:00:00", "WIRE", "100.00", posted="2026-05-31 09:00:00", **wire),
        practice._pay("Z3", "2026-05-30", "10:00:00", "WIRE", "10.00", posted="2026-06-01 00:00:00", **wire),
    ]
    found["alert_history"].append(practice._alert("AL9", "C1", "A1", "2026-05-29", "2026-06-05"))
    found["alert_history_transaction"] += [{"alert_history_id": "AL9", "transaction_id": t} for t in ("Z1", "Z2", "Z3")]
    return found


@pytest.fixture(scope="module")
def late_alert_world(tmp_path_factory):
    """The practice world with those payments, built once and saved: (folder, build number)."""
    folder = tmp_path_factory.mktemp("late_alert")
    practice.rows = with_alerted_late_payments
    try:
        spark = GoldSpark(folder)
        run_sql = runner(spark)
        tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        build = load.build(spark, run_sql, PRACTICE, "GLD_LATE_ALERT", NOW)["build"]
    finally:
        practice.rows = REAL_PRACTICE_ROWS
    local.save(spark, folder)
    return folder, build


@pytest.fixture
def late_alert_copy(late_alert_world, tmp_path):
    """A private copy of that world: (session, SQL runner, build number)."""
    spark = GoldSpark(tmp_path)
    local.restore(spark, late_alert_world[0])
    return spark, runner(spark), late_alert_world[1]


def test_a_payment_behind_an_alert_counts_from_the_day_it_was_recorded_not_the_day_of_the_alert(late_alert_copy):
    _, run_sql, _ = late_alert_copy
    party = run_sql(
        f"SELECT `as_of_date` AS d, `alerted_payments_to_date` AS n FROM {PRACTICE.table('counterparty_profile')} "
        "WHERE `counterparty_id` = 'CP1' ORDER BY d"
    )
    # R01 (the older alert) always counts. 31 May: Z2 (recorded that day) counts, Z1 and Z3 (recorded later) do not.
    # 2 June: all three count.
    assert [(r["d"], int(r["n"])) for r in party] == [("2026-05-31", 2), ("2026-06-02", 4)]
    behind = run_sql(
        f"SELECT `as_of_date` AS d, `payments_behind_to_date` AS n, `amount_behind_usd_to_date` AS usd "
        f"FROM {PRACTICE.table('alert_analytics')} WHERE `alert_reason` = 'CASH_ACTIVITY' ORDER BY d"
    )
    assert [(r["d"], int(r["n"]), float(r["usd"])) for r in behind] == [
        ("2026-05-31", 4, 13100.00),  # P01, P02, R01 and Z2
        ("2026-06-02", 6, 14656.66),  # and Z1 and Z3
    ]


def test_the_second_calculator_and_the_past_day_proof_agree_on_late_recorded_alert_payments(late_alert_copy):
    _, run_sql, build = late_alert_copy
    results, examples = job.recalculate(run_sql, PRACTICE, build)
    assert examples == [] and failures(results) == set()
    for day in ("2026-05-31", "2026-06-02"):
        assert failures(checks.cut_off(run_sql, PRACTICE, build, day)) == set(), day


def test_the_past_day_proof_and_the_second_calculator_catch_a_count_that_ignores_the_recording_day(late_alert_copy):
    spark, run_sql, build = late_alert_copy
    # what dataset B's Gold held before the fix: the late payment Z1 counted on 31 May
    spark.db.execute(
        f"UPDATE {named(PRACTICE, 'counterparty_profile')} SET alerted_payments_to_date = 3 "
        "WHERE counterparty_id = 'CP1' AND as_of_date = '2026-05-31'"
    )
    spark.db.execute(
        f"UPDATE {named(PRACTICE, 'alert_analytics')} SET payments_behind_to_date = 5, amount_behind_usd_to_date = 14646.66 "
        "WHERE alert_reason = 'CASH_ACTIVITY' AND as_of_date = '2026-05-31'"
    )
    found = failures(checks.cut_off(run_sql, PRACTICE, build, "2026-05-31"))
    assert {("counterparty_profile", "same_without_the_future:2026-05-31"),
            ("alert_analytics", "same_without_the_future:2026-05-31")} <= found
    results, _ = job.recalculate(run_sql, PRACTICE, build)
    assert {r.table.rsplit(".", 1)[-1] for r in results if not r.passed} >= {"counterparty_profile", "alert_analytics"}


# ── C-088 / D-160: the past-day proof on a month end on which nothing was recorded ──
def test_the_past_day_proof_passes_on_a_month_end_with_no_payment_recorded_that_day(tmp_path):
    def quiet_month_end():
        """Output: the practice rows with the only payment of 31 May recorded on the 29th and one in June, so 31 May
        is a quiet month end that later data confirms.
        """
        found = REAL_PRACTICE_ROWS()
        wire = {"originator_account_id": "A1", "beneficiary_counterparty_id": "CP1", "beneficiary_country_code": "XX"}
        found["payment_transaction"].append(practice._pay("Z9", "2026-06-02", "09:00:00", "WIRE", "10.00", **wire))
        for row in found["payment_transaction"]:
            if row["transaction_id"] == "P11":
                row.update(event_date="2026-05-29", event_ts="2026-05-29 09:00:00", posted_ts="2026-05-29 23:00:00")
        return found

    practice.rows = quiet_month_end
    try:
        spark = GoldSpark(tmp_path)
        run_sql = runner(spark)
        tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        build = load.build(spark, run_sql, PRACTICE, "GLD_QUIET", NOW)["build"]
    finally:
        practice.rows = REAL_PRACTICE_ROWS
    stored = run_sql(f"SELECT count(*) AS n FROM {PRACTICE.table('account_window')} WHERE `as_of_date` = '2026-05-31'")
    assert int(stored[0]["n"]) > 0  # the month end exists in the full build, because June data follows it
    results = checks.cut_off(run_sql, PRACTICE, build, "2026-05-31")
    assert failures(results) == set() and sum(r.rows_checked for r in results) > 0


def test_the_cut_places_know_their_day_and_ordinary_places_do_not():
    cut = checks.CutPlaces(CATALOG, through="2026-05-31")
    assert cut.through == "2026-05-31" and not hasattr(GOLD, "through")
    assert "to_date('2026-05-31')" in features.shared_views(cut, 1)[2][1]
    assert "to_date(" not in features.shared_views(GOLD, 1)[2][1]  # an ordinary build's SQL is unchanged


def test_counting_an_alert_or_case_result_before_closing_fails_the_practice(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "_closed_as", lambda alias, column, value: f"{alias}.`{column}` = '{value}'")
    verdict = practice_with(tmp_path)
    assert verdict["ok"] is False and any("reports_filed_to_date" in line for line in verdict["wrong"])


def test_counting_later_closings_in_the_history_numbers_fails_the_practice(tmp_path, monkeypatch):
    # consistent with itself, so only the hand-worked values can notice it
    monkeypatch.setattr(analytics, "CLOSED", "g.`closed_date` IS NOT NULL")
    monkeypatch.setattr(analytics, "STILL_OPEN", "g.`closed_date` IS NULL")
    verdict = practice_with(tmp_path)
    assert verdict["ok"] is False and any(line.startswith("alert_analytics") for line in verdict["wrong"])


def test_history_counts_that_do_not_add_up_are_refused_by_the_tables_own_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(analytics, "CLOSED", "g.`closed_date` IS NOT NULL")
    with pytest.raises(RuntimeError, match="alert_analytics: CHECK rule"):
        practice_with(tmp_path)


def test_a_shipment_sent_after_the_day_fails_the_practice(tmp_path, monkeypatch):
    real = indicators._trade
    early = lambda places: [(n, q.replace("h.`ship_date` <= k.`as_of_date`", "h.`ship_date` IS NOT NULL")) for n, q in real(places)]
    monkeypatch.setattr(indicators, "_trade", early)
    verdict = practice_with(tmp_path)
    assert verdict["ok"] is False and any("shipped_to_invoiced_ratio_90d" in line for line in verdict["wrong"])


def test_a_crypto_sale_made_after_the_day_fails_the_practice(tmp_path, monkeypatch):
    monkeypatch.setattr(indicators, "_recent", lambda column: f"{column} > date_add(k.`as_of_date`, -90)")
    verdict = practice_with(tmp_path)
    assert verdict["ok"] is False and any("crypto_sold_usd_90d" in line for line in verdict["wrong"])


def planted(monkeypatch, table, old, new):
    """Changes a text in one table's build statements; the test fails if the text is not there."""
    seen = []

    def wrap(make):
        """Output: a maker whose statements carry the mistake."""

        def made(places, build):
            """Output: (steps, final view) with the text changed."""
            steps, final = make(places, build)
            seen.extend(name for name, query in steps if old in query)
            return [(name, query.replace(old, new)) for name, query in steps], final

        return made

    monkeypatch.setattr(load, "STEPS", tuple((n, wrap(m) if n == table else m) for n, m in load.STEPS))
    return seen


@pytest.mark.parametrize(
    "table, old, new, noticed",
    [
        ("business_profile", "AND o.`valid_from` <= k.`as_of_date` AND", "AND", "BZ2 2026-05-31 owner_people"),
        (
            "typology_indicator",
            "AND (a.`reversed_recorded_date` IS NULL OR a.`reversed_recorded_date` > k.`as_of_date`) LEFT JOIN",
            "LEFT JOIN",
            "real_estate_out_usd_90d",
        ),
        (
            "customer_profile",
            " AND (a.`closed_date` IS NULL OR a.`closed_date` >= k.`as_of_date`)",
            "",
            "C1 2026-05-31 accounts_open",
        ),
    ],
)
def test_mistakes_the_phase_review_found_unnoticed_now_fail_the_practice(tmp_path, monkeypatch, table, old, new, noticed):
    seen = planted(monkeypatch, table, old, new)
    verdict = practice_with(tmp_path)
    assert seen and verdict["ok"] is False
    assert any(noticed in line for line in verdict["wrong"]), verdict["wrong"]


def test_the_hand_worked_values_cover_every_stage_b_table_and_the_later_traps():
    found = practice.expected()
    assert {t.name for t in schema.stage_b_tables()} <= {table for table, *_ in found}
    by_hand = {(table, subject, column): value for table, subject, _, column, value in found}
    # the alert closing in June is still open, the June shipment unsent and the June sale unmade
    assert by_hand[("customer_profile", "CB1", "alerts_open")] == 1
    assert by_hand[("typology_indicator", "CB1", "shipped_to_invoiced_ratio_90d")] == 0.5
    assert by_hand[("typology_indicator", "CB1", "crypto_sold_usd_90d")] == 0
    assert by_hand[("customer_profile", "C1", "reports_filed_to_date")] == 0


@pytest.mark.parametrize(
    "table",
    ["account_profile", "customer_profile", "counterparty_profile", "business_profile", "typology_indicator", "customer_sensitive_profile"],
)
def test_a_missing_month_end_row_is_caught(copy, table):
    spark, run_sql, build = copy
    name = named(PRACTICE, table)
    spark.db.execute(f"DELETE FROM {name} WHERE rowid = (SELECT min(rowid) FROM {name})")
    assert (table, "every_subject_at_each_month_end") in failures(checks.run(run_sql, PRACTICE, build))


# ── every check can fail ──
def test_all_checks_pass_on_an_untouched_build(copy):
    _, run_sql, build = copy
    results = checks.run(run_sql, PRACTICE, build)
    assert failures(results) == set()
    # the practice writes no audit events, so only that check looks at nothing
    assert [r.rule_id for r in results if not r.rows_checked] == ["audit_chain_intact"]


@pytest.mark.parametrize(
    "table, change, found",
    [
        ("account_activity", "SET amount_usd = amount_usd + 1", ("account_activity", "equals_silver_payment_sides")),
        ("account_window", "SET in_usd_30d = in_usd_30d + 1", ("account_window", "recalculated:in_usd_30d")),
        ("account_window", "SET out_usd_30d = out_usd_30d + 1", ("account_window", "recalculated:out_usd_30d")),
        ("customer_window", "SET tx_count_30d = tx_count_30d + 1", ("customer_window", "equals_accounts:tx_count_30d")),
        ("customer_window", "SET in_usd_30d = in_usd_30d + 1", ("customer_window", "equals_accounts:in_usd_30d")),
        ("transaction_indicator", "SET amount_usd = amount_usd + 1", ("transaction_indicator", "equals_silver_payments")),
        (
            "counterparty_profile",
            "SET received_from_us_usd_90d = received_from_us_usd_90d + 1",
            ("counterparty_profile", "recalculated:received_from_us_usd_90d"),
        ),
        ("alert_analytics", "SET raised_to_date = raised_to_date + 1", ("alert_analytics", "adds_up_to_silver_history")),
        (
            "investigation_analytics",
            "SET opened_to_date = opened_to_date + 1",
            ("investigation_analytics", "adds_up_to_silver_history"),
        ),
    ],
)
def test_a_planted_wrong_value_is_caught(copy, table, change, found):
    spark, run_sql, build = copy
    spark.db.execute(f"UPDATE {named(PRACTICE, table)} {change}")
    assert found in failures(checks.run(run_sql, PRACTICE, build))


def test_a_missing_day_is_caught(copy):
    spark, run_sql, build = copy
    spark.db.execute(f"DELETE FROM {named(PRACTICE, 'account_window')} WHERE account_id = 'A1' AND as_of_date = '2026-05-01'")
    found = failures(checks.run(run_sql, PRACTICE, build))
    assert ("account_window", "every_active_day_has_a_row") in found
    assert ("account_features_daily", "one_row_per_subject_day") in found


def test_a_repeated_row_is_caught(copy):
    spark, run_sql, build = copy
    table = named(PRACTICE, "account_features_daily")
    spark.db.execute(f"INSERT INTO {table} SELECT * FROM {table} LIMIT 1")
    assert ("account_features_daily", "key_unique") in failures(checks.run(run_sql, PRACTICE, build))


def test_a_column_nobody_listed_is_caught(copy):
    spark, run_sql, build = copy
    full = PRACTICE.table("account_features_daily")
    spark.db.execute(f'ALTER TABLE "{full}" ADD COLUMN full_name TEXT')
    spark.columns[full].append(("full_name", "STRING"))
    assert ("account_features_daily", "only_the_listed_columns") in failures(checks.run(run_sql, PRACTICE, build))


# ── the second calculator ──
def test_the_second_calculator_agrees_with_gold_on_every_practice_row(copy):
    _, run_sql, build = copy
    results, examples = reference.run(run_sql, PRACTICE, build)
    assert examples == [] and failures(results) == set()
    assert len(results) == 7 and all(r.rows_checked for r in results)


def test_the_second_calculator_agrees_with_every_stage_b_table(copy):
    _, run_sql, build = copy
    results, examples = reference_b.run(run_sql, PRACTICE, build)
    assert examples == [] and failures(results) == set()
    assert {r.table.rsplit(".", 1)[-1] for r in results} == {t.name for t in schema.stage_b_tables()}
    assert all(r.rows_checked for r in results)


@pytest.mark.parametrize(
    "table, change",
    [
        ("account_window", "SET senders_30d = senders_30d + 1"),
        ("account_features_daily", "SET window_complete = 1 - window_complete"),
        ("account_behaviour_daily", "SET circles_2step_30d = circles_2step_30d + 1"),
        ("customer_window", "SET own_transfer_usd_30d = own_transfer_usd_30d + 1"),
        ("customer_features_daily", "SET shared_device_customer_count_30d = 9"),
        ("customer_behaviour_daily", "SET foreign_sessions_30d = foreign_sessions_30d + 1"),
        ("network_edge_daily", "SET event_count = event_count + 1"),
        ("transaction_indicator", "SET is_rapid_out = 1 - is_rapid_out"),
        ("account_profile", "SET holders_count = holders_count + 1"),
        ("customer_profile", "SET kyc_versions_to_date = kyc_versions_to_date + 1"),
        ("counterparty_profile", "SET new_accounts_30d = new_accounts_30d + 1"),
        ("business_profile", "SET directors = directors + 1"),
        ("typology_indicator", "SET cash_regions_30d = cash_regions_30d + 1"),
        ("alert_analytics", "SET repeat_customers_to_date = repeat_customers_to_date + 1"),
        ("investigation_analytics", "SET from_alerts_to_date = from_alerts_to_date + 1"),
        ("customer_sensitive_profile", "SET is_pep = 1 - coalesce(is_pep, 0)"),
    ],
)
def test_the_second_calculator_catches_a_wrong_value_in_each_table(copy, table, change):
    spark, run_sql, build = copy
    spark.db.execute(f"UPDATE {named(PRACTICE, table)} {change}")
    results, examples = job.recalculate(run_sql, PRACTICE, build)
    assert (table, "second_calculator") in failures(results) and examples


def test_the_second_calculator_catches_a_missing_and_an_invented_link(copy):
    spark, run_sql, build = copy
    table = named(PRACTICE, "network_edge_daily")
    spark.db.execute(f"DELETE FROM {table} WHERE edge_type = 'SHARED_DEVICE'")
    assert ("network_edge_daily", "second_calculator") in failures(reference.run(run_sql, PRACTICE, build)[0])


def test_a_column_the_second_calculator_does_not_work_out_counts_as_a_failure():
    stored = {("A1", date(2026, 5, 1)): {c.name: None for c in schema.table("account_features_daily").columns}}
    examples = []
    found = reference.compare("account_features_daily", stored, {("A1", date(2026, 5, 1)): {}}, examples)
    assert found.rows_failed == 1 and "not worked out" in examples[0]


def test_the_stage_b_calculators_small_helpers():
    assert reference_b.divided(1, 4) == 0.25 and reference_b.divided(1, 0) is None
    assert reference_b.divided(None, 4) is None and reference_b.divided(1, None) is None
    day = date(2026, 5, 31)
    assert reference_b.after("2026-05-02", day, 30) and not reference_b.after("2026-05-01", day, 30)
    assert not reference_b.after("2026-06-01", day, 30) and not reference_b.after(None, day, 30)
    assert reference_b.closed_by({"closed_date": "2026-05-31"}, day)
    assert not reference_b.closed_by({"closed_date": "2026-06-01"}, day) and not reference_b.closed_by({"closed_date": None}, day)


def test_values_are_compared_exactly_enough():
    assert reference.same(None, None) and not reference.same(0, None) and not reference.same(None, 0)
    assert reference.same(1, True) and reference.same("10.50", 10.5) and not reference.same(10.51, 10.5)
    assert reference.same("INDIVIDUAL", "INDIVIDUAL") and reference.cents("12.345") in (1234, 1235)
    assert reference.cents(None) == 0 and reference.as_day("2026-05-01 10:00:00") == date(2026, 5, 1)


def test_an_id_that_could_change_a_command_is_refused():
    assert reference.listed(["ACC-1", "B_2"]) == "'ACC-1', 'B_2'"
    for bad in ("a'b", "a b", "a;b", "", "a)--"):
        with pytest.raises(ValueError):
            reference.listed([bad])


def test_the_sample_is_the_same_each_time(copy):
    _, run_sql, build = copy
    held = {"A1": set(), "A2": set(), "A3": set(), "A4": set()}
    first = reference.sample(run_sql, PRACTICE, build, "account", held, 2)
    assert first == reference.sample(run_sql, PRACTICE, build, "account", held, 2) and set(first) <= set(held)


# ── what Gold may read, and what it may hold ──
def test_gold_may_read_only_its_listed_silver_tables():
    for name in SILVER_READ:
        assert GOLD.silver_table(name) == f"{CATALOG}.silver.{name}"
    for name in ("customer_pii", "counterparty_pii", "quarantine_record", "watchlist_entry", "legacy_alert"):
        with pytest.raises(KeyError):
            GOLD.silver_table(name)


def test_no_gold_column_holds_personal_or_free_text():
    for table in schema.tables():
        for column in table.columns:
            assert column.name not in FORBIDDEN_COLUMNS, table.name
            assert not column.name.endswith("_token"), column.name
            assert column.name not in SENSITIVE_COLUMNS or table.name in SENSITIVE_TABLES, table.name


def test_the_sensitive_table_has_an_area_of_its_own():
    for places, area in ((GOLD, "gold_sensitive"), (PRACTICE, "gold_test")):
        assert places.table("customer_sensitive_profile") == f"{CATALOG}.{area}.customer_sensitive_profile"
    assert GOLD.table("customer_profile") == f"{CATALOG}.gold.customer_profile"
    assert "gold_sensitive" in GOLD.schemas


def test_only_the_sensitive_builder_names_the_sensitive_facts():
    folder = shared.ROOT / "aml_platform" / "gold"
    allowed = {"__init__.py", "sensitive.py", "practice.py", "reference_b.py"}  # the last two only test
    for path in folder.glob("*.py"):
        if path.name in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        for column in SENSITIVE_COLUMNS:
            assert not re.search(rf"\b{column}\b", text), (path.name, column)


def test_the_history_views_name_their_columns_so_free_text_cannot_ride_along():
    for make in (analytics.alert_analytics_views, analytics.investigation_analytics_views):
        steps, _ = make(GOLD, 1)
        assert not any("h.*" in query or "summary_text" in query for _, query in steps)


def test_gold_code_never_names_the_answer_key():
    folder = shared.ROOT / "aml_platform" / "gold"
    for path in folder.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"ground_truth|\.eval\.|illicit|planted_case", text), path.name


def test_the_approved_columns_of_the_designed_tables_are_kept():
    for table in schema.tables():
        if not table.designed:
            continue
        designed = model.tables()[f"gold.{table.name}"]["columns"]
        held = {c.name: c.kind for c in table.columns}
        assert all(held[c["name"]] == c["type"] for c in designed), table.name


def test_every_gold_column_is_described_in_the_catalog(copy):
    _, run_sql, build = copy
    rows = run_sql(f"SELECT * FROM {PRACTICE.table('feature_catalog')} WHERE `_gold_build` = {build}")
    described = {(r["table_name"], r["column_name"]) for r in rows}
    wanted = {(t.name, c.name) for t in schema.tables() if t.name != "feature_catalog" for c in t.columns}
    assert described == wanted and all(r["meaning"] and r["timing"] for r in rows)


def test_facts_with_no_history_say_so():
    by_name = {(t.name, c.name): c.timing for t in schema.tables() for c in t.columns}
    for name in ("high_risk_out_usd_30d", "customer_type", "shared_address_customers", "foreign_sessions_30d"):
        assert by_name[("customer_behaviour_daily", name)] == schema.NO_HISTORY, name
    assert by_name[("account_window", "high_risk_out_usd_30d")] == schema.NO_HISTORY
    assert by_name[("customer_features_daily", "cash_vs_business_expected_ratio")] == schema.NO_HISTORY


@pytest.mark.parametrize(
    "table, column, timing",
    [
        ("transaction_indicator", "is_anonymizer_session", schema.NO_HISTORY),
        ("transaction_indicator", "is_high_risk_country", schema.NO_HISTORY),
        ("counterparty_profile", "category_code", schema.NO_HISTORY),
        ("business_profile", "employee_count", schema.NO_HISTORY),
        ("typology_indicator", "invoices_overpaid_90d", spec.BY_ITS_DATE),
        ("typology_indicator", "shipped_to_invoiced_ratio_90d", spec.BY_ITS_DATE),
        ("typology_indicator", "crypto_swaps_90d", spec.BY_ITS_DATE),
    ],
)
def test_stage_b_values_say_how_they_depend_on_time(table, column, timing):
    assert next(c for c in schema.table(table).columns if c.name == column).timing == timing


def _added_up(query: str) -> list[str]:
    """Output: what each avg( and sum( in a statement adds up."""
    found = []
    for start in re.finditer(r"\b(?:avg|sum)\(", query):
        depth, at = 1, start.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(query[at], 0)
            at += 1
        found.append(query[start.end() : at - 1])
    return found


def test_no_gold_calculation_adds_up_approximate_numbers():
    """Spark adds in no fixed order, so a sum of DOUBLEs can differ in its last digit from one run to
    the next, and the rebuild without the future then finds a difference (C-063).
    """
    checked = 0
    for table, make in load.STEPS:
        for name, query in make(GOLD, 1)[0]:
            for argument in _added_up(query):
                checked += 1
                if "AS DOUBLE" in argument:
                    assert re.fullmatch(r"CAST\(.*AS DECIMAL\(\d+,\d+\)\)", argument, re.DOTALL), (table, name, argument)
    assert checked > 50


def test_the_check_on_adding_up_sees_an_approximate_average():
    assert _added_up("SELECT avg(CAST(x AS DOUBLE)) FROM t") == ["CAST(x AS DOUBLE)"]
    assert _added_up("sum(CASE WHEN (a) THEN b END) + 1") == ["CASE WHEN (a) THEN b END"]


# ── numbered builds ──
def test_building_the_same_silver_again_adds_nothing(copy):
    spark, run_sql, build = copy
    again = load.build(spark, run_sql, PRACTICE, "GLD_T3", NOW)
    assert (again["build"], again["kind"], again["filled"]) == (build, "done", [])


def test_changed_silver_makes_a_new_build_and_keeps_the_old_one(copy):
    spark, run_sql, build = copy
    before = run_sql(f"SELECT * FROM {PRACTICE.table('account_window')} WHERE `_gold_build` = {build} ORDER BY 1, 2")
    table = f'"{PRACTICE.silver_table("payment_transaction")}"'
    spark.db.execute(f"UPDATE {table} SET _loaded_at = '2026-07-01 00:00:00' WHERE transaction_id = 'P01'")
    made = load.build(spark, run_sql, PRACTICE, "GLD_T4", NOW)
    assert (made["build"], made["kind"]) == (build + 1, "new")
    after = run_sql(f"SELECT * FROM {PRACTICE.table('account_window')} WHERE `_gold_build` = {build} ORDER BY 1, 2")
    assert after == before


def test_a_build_that_stopped_part_way_is_finished_under_the_same_number(copy, monkeypatch):
    spark, run_sql, build = copy
    table = f'"{PRACTICE.silver_table("payment_transaction")}"'
    spark.db.execute(f"UPDATE {table} SET _loaded_at = '2026-07-02 00:00:00' WHERE transaction_id = 'P01'")
    real = load.fill

    def stop(run_sql, places, name, *rest):
        """Fails at the third table."""
        if name == "account_window":
            raise RuntimeError("stopped")
        real(run_sql, places, name, *rest)

    monkeypatch.setattr(load, "fill", stop)
    with pytest.raises(RuntimeError, match="stopped"):
        load.build(spark, run_sql, PRACTICE, "GLD_T5", NOW)
    monkeypatch.setattr(load, "fill", real)
    done = load.build(spark, run_sql, PRACTICE, "GLD_T6", NOW)
    assert (done["build"], done["kind"]) == (build + 1, "resume")
    assert done["kept_from_earlier_attempt"] == ["account_activity", "network_edge_daily"]
    first = run_sql(f"SELECT count(*) AS n FROM {PRACTICE.table('account_activity')} WHERE `_gold_build` = {build + 1}")
    assert int(first[0]["n"]) == done["rows"]["account_activity"] > 0
    assert failures(checks.run(run_sql, PRACTICE, build + 1)) == set()


def test_gold_only_adds_rows_and_never_changes_or_removes_anything(world):
    for statement in world[1].statements:
        start = statement.split(" ", 1)[0]
        assert start in ("SELECT", "INSERT", "CREATE", "SHOW", "DESCRIBE", "ALTER"), statement[:80]
        assert not re.search(r"\b(DROP|DELETE|TRUNCATE|MERGE|UPDATE)\b|REPLACE TABLE", statement), statement[:80]
        if start == "ALTER":
            assert " ADD CONSTRAINT " in statement


def test_changed_code_makes_a_new_build_so_a_wrong_one_does_not_stay(copy, monkeypatch):
    spark, run_sql, build = copy
    monkeypatch.setattr(load, "code_fingerprint", lambda folder=None: "corrected-code")
    made = load.build(spark, run_sql, PRACTICE, "GLD_T7", NOW)
    assert (made["build"], made["kind"]) == (build + 1, "new")


def test_the_code_fingerprint_ignores_line_endings_and_sees_every_defining_file(tmp_path):
    for name in load.DEFINING:
        (tmp_path / name).write_bytes(b"a = 1\nb = 2\n")
    first = load.code_fingerprint(tmp_path)
    (tmp_path / load.DEFINING[0]).write_bytes(b"a = 1\r\nb = 2\r\n")
    assert load.code_fingerprint(tmp_path) == first
    for name in load.DEFINING:
        before = load.code_fingerprint(tmp_path)
        (tmp_path / name).write_bytes(b"a = 3\n")
        assert load.code_fingerprint(tmp_path) != before, name


def test_a_practice_stopped_while_writing_its_rows_is_not_written_twice(tmp_path):
    spark = GoldSpark(tmp_path)
    run_sql = runner(spark)
    tables.provision(run_sql, PRACTICE, practice.SILVER)
    whole = practice.rows()
    first = {name: whole[name] for name in list(whole)[:3]}
    real = practice.rows
    practice.rows = lambda: first
    try:
        practice.insert_rows(spark, run_sql, PRACTICE)
    finally:
        practice.rows = real
    verdict = practice.self_test(spark, run_sql, PRACTICE, "GLD_T", NOW)
    assert verdict["ok"] is True, verdict


def an_earlier_world(real):
    """Output: the practice rows as an earlier stage had them: without the later payments."""
    found = real()
    found["payment_transaction"] = [r for r in found["payment_transaction"] if not r["transaction_id"].startswith(("Q", "R"))]
    return found


def test_a_changed_practice_world_gets_a_fresh_area(tmp_path, monkeypatch):
    real = practice.rows
    spark = GoldSpark(tmp_path)
    run_sql = runner(spark)
    monkeypatch.setattr(practice, "rows", lambda: an_earlier_world(real))
    earlier = practice.places(CATALOG)
    tables.provision(run_sql, earlier, practice.SILVER)
    practice.self_test(spark, run_sql, earlier, "GLD_OLD", NOW)
    monkeypatch.setattr(practice, "rows", real)
    today = practice.places(CATALOG)
    assert today.gold != earlier.gold and today.gold.startswith("gold_test_")
    tables.provision(run_sql, today, practice.SILVER)
    verdict = job.try_practice(spark, run_sql, today)
    assert verdict["ok"] is True, verdict


def test_an_area_filled_with_another_world_is_refused(tmp_path, monkeypatch):
    real = practice.rows
    spark = GoldSpark(tmp_path)
    run_sql = runner(spark)
    tables.provision(run_sql, PRACTICE, practice.SILVER)
    monkeypatch.setattr(practice, "rows", lambda: an_earlier_world(real))
    practice.insert_rows(spark, run_sql, PRACTICE)
    monkeypatch.setattr(practice, "rows", real)
    with pytest.raises(RuntimeError, match="payment_transaction holds"):
        practice.insert_rows(spark, run_sql, PRACTICE)


def test_the_practice_area_name_follows_the_rows_and_the_table_shapes(monkeypatch):
    first = practice.area()
    assert practice.area() == first and re.fullmatch(r"gold_test_[0-9a-f]{8}", first)
    real = schema.description
    monkeypatch.setattr(schema, "description", lambda name: (*real(name)[:1], ["x > 0"], False))
    assert practice.area() != first


def test_a_cash_place_counts_as_new_only_when_never_used_or_idle_for_long(copy):
    spark, run_sql, build = copy
    columns = tables.practice_silver("payment_transaction")[0]
    extra = [
        practice._pay(number, day, "09:00:00", "CASH_DEPOSIT", "10.00", beneficiary_account_id="A3", location_id=place)
        for number, day, place in (("X1", "2026-01-20", "L2"), ("X2", "2026-04-01", "L1"), ("X3", "2026-05-20", "L1"))
    ]
    rows = [{c: {**practice.LINEAGE, "_record_hash": row["transaction_id"], **row}.get(c) for c, _, _ in columns} for row in extra]
    bronze_tables.append(spark, run_sql, PRACTICE.silver_table("payment_transaction"), columns, rows)
    made = load.build(spark, run_sql, PRACTICE, "GLD_T8", NOW)
    found = run_sql(
        f"SELECT `new_cash_places_30d` AS n FROM {PRACTICE.table('account_behaviour_daily')} "
        f"WHERE `_gold_build` = {made['build']} AND `account_id` = 'A3' AND `as_of_date` = '2026-05-20'"
    )
    # L2 on 05-05 came back after 105 days; L1 on 05-20 was used 49 days before
    assert made["build"] == build + 1 and int(found[0]["n"]) == 1
    results, examples = reference.run(run_sql, PRACTICE, made["build"])
    assert examples == [] and failures(results) == set()
    assert failures(checks.run(run_sql, PRACTICE, made["build"])) == set()


def test_every_value_in_the_catalog_has_a_sensitivity_and_profile_facts_are_marked():
    rows = {(r["table_name"], r["column_name"]): r["sensitivity"] for r in schema.catalog_rows()}
    assert set(rows.values()) == {"ACTIVITY", "FROM_PROFILE", "SENSITIVE"}
    secret = {key for key, value in rows.items() if value == "SENSITIVE"}
    assert {table for table, _ in secret} == set(SENSITIVE_TABLES)
    assert {column for _, column in secret} >= set(SENSITIVE_COLUMNS)
    assert rows[("customer_profile", "kyc_risk_rating")] == "FROM_PROFILE"
    for name in schema.USES_PROFILE:
        marked = [value for (_, column), value in rows.items() if column == name]
        assert marked and set(marked) == {schema.FROM_PROFILE}, name


# ── real Spark's adapter (the parts that need no Spark) ──
def test_table_names_become_temporary_views_for_real_spark():
    found = spark_local.translate(f"SELECT * FROM {CATALOG}.gold.account_window w")
    assert found == f"SELECT * FROM {CATALOG}__gold__account_window w"
    assert spark_local.alias("a.b.c") == "a__b__c"
    assert spark_local.Row(a=1).asDict() == {"a": 1} and spark_local.Answer([{"a": 1}]).collect() == [{"a": 1}]


# ── the program that runs in Databricks, on small data built through Bronze and Silver ──
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """One small part, accepted."""
    base = tmp_path_factory.mktemp("made")
    layout = cloud_job.layout_for(str(base), CATALOG)
    writer.generate(HALF_PART, layout, parts=1, save_by="part")
    writer.accept_parts(layout, HALF_PART, 1, "CHK_TEST")
    return base


@pytest.fixture(scope="module")
def silver_data(tmp_path_factory, made):
    """Bronze loaded and Silver built by the Silver job from the small data, saved for reuse."""
    base = tmp_path_factory.mktemp("silver")
    volumes = base / "volumes"
    shutil.copytree(made, volumes)
    layout = cloud_job.layout_for(str(volumes), CATALOG)
    spark = GoldSpark(volumes)
    run_sql, bronze = runner(spark), BronzePlaces(CATALOG)
    bronze_tables.provision(run_sql, bronze, ["landing.releases"])
    transform.register(spark, KEY)
    silver_tables.provision(run_sql, SilverPlaces(CATALOG))
    release.publish(layout, HALF_PART, base / "releases", 1)
    loader.load(spark, run_sql, bronze, layout.landing, base / "releases", code_version="t")
    summary = silver_job.main(["--step", "silver"], spark=spark, key=KEY)
    assert summary["status"] == "SUCCEEDED"
    local.save(spark, base)
    return base


def from_silver(silver_data, folder):
    """Output: a new session holding the saved Silver."""
    spark = GoldSpark(folder)
    local.restore(spark, silver_data)
    return spark


@pytest.fixture(scope="module")
def job_run(tmp_path_factory, silver_data):
    """One run of the Gold job on the small data: (session, summary, the pass marks for it)."""
    spark = from_silver(silver_data, tmp_path_factory.mktemp("gold"))
    spark.statements.clear()
    summary = job.main(["--step", "gold2", "--code-version", "abc1234"], spark=spark)
    rows = summary["build"]["rows"]
    small = {"tables": 18, "rows": {name: rows[name] for name in STEPS["gold2"]["rows"]}}
    return spark, summary, small


def test_the_job_builds_proves_and_records(job_run):
    spark, summary, _ = job_run
    assert summary["status"] == "SUCCEEDED", summary
    assert summary["practice"]["ok"] is True and summary["silver_rows_held_back"] == 0
    area = practice.area()
    assert summary["practice_area"] == area
    assert any(s.startswith(f"INSERT INTO {CATALOG}.{area}.") for s in spark.statements)
    assert not any(s.startswith(f"INSERT INTO {CATALOG}.gold_test.") for s in spark.statements)
    assert summary["checks"]["failed"] == [] and summary["second_calculator"]["failed"] == []
    assert summary["cut_off"]["failed"] == [] and summary["cut_off"]["rows"] > 0
    assert summary["build_again"] == {"kind": "done", "filled": [], "same_rows": True}
    assert summary["silver_unchanged"] is True and summary["audit_events"] == 1
    run_sql = runner(spark)
    run = run_sql(f"SELECT * FROM {GOLD.record('pipeline_run')} WHERE `run_id` = '{summary['run_id']}'")[0]
    assert run["layer"] == "GOLD" and run["run_status"] == "SUCCEEDED" and run["rows_out"] == summary["gold_rows"]
    saved = run_sql(f"SELECT count(*) AS n FROM {GOLD.record('data_quality_result')} WHERE `run_id` = '{summary['run_id']}'")
    assert int(saved[0]["n"]) > summary["checks"]["run"]
    assert bronze_audit.verify(run_sql, GOLD, STREAM) == (1, 0)


def test_the_job_on_real_shaped_data_finds_facts(job_run):
    summary = job_run[1]
    assert summary["facts_present"]["rapid_out_usd_30d"] > 0 and summary["facts_present"]["new_parties_30d"] > 0
    assert summary["patterns_present"]["real_estate_out_usd_90d"] > 0 and summary["patterns_present"]["luxury_out_usd_90d"] > 0
    rows = summary["build"]["rows"]
    assert all(rows[t.name] > 0 for t in schema.stage_b_tables())
    assert summary["build"]["rows"]["network_edge_daily"] > 0 and summary["second_calculator"]["rows"] > 0


def test_the_job_never_reads_the_answer_key_the_raw_layer_or_personal_data(job_run):
    asked = [s for s in job_run[0].statements if s.startswith(("SELECT ", "INSERT ", "CREATE OR REPLACE TEMP VIEW "))]
    assert len(asked) > 100
    allowed = {f"{CATALOG}.{schema_name}.{t}" for schema_name in ("silver", "gold_test") for t in SILVER_READ}
    writes_sensitive = re.compile(rf"INSERT INTO {CATALOG}\.(gold_sensitive\.customer_sensitive_profile|gold_test\w*\.)")
    for statement in asked:
        if any(f"`{column}`" in statement for column in SENSITIVE_COLUMNS):
            if statement.startswith("INSERT "):
                assert writes_sensitive.match(statement), statement[:120]
            elif statement.startswith("CREATE "):
                assert re.match(r"CREATE OR REPLACE TEMP VIEW (gold_cut_kyc_profile|gold_se_\w+|gold_sensitive_new) ", statement), statement[:120]
    assert any(s.startswith(f"INSERT INTO {CATALOG}.gold_sensitive.customer_sensitive_profile") for s in asked)
    for statement in asked:
        assert not re.search(r"\.(eval|bronze|silver_restricted|silver_test)\.", statement), statement[:120]
        for column in FORBIDDEN_COLUMNS:
            if not re.match(rf"INSERT INTO {CATALOG}\.gold_test\w*\.", statement):
                assert f"`{column}`" not in statement, (column, statement[:120])
        for found in re.findall(rf"{CATALOG}\.silver\.\w+", statement):
            assert found in allowed, found


def test_the_job_never_changes_silver(job_run):
    for statement in job_run[0].statements:
        assert not re.match(rf"(INSERT INTO|CREATE TABLE|ALTER TABLE) {CATALOG}\.silver\.", statement), statement[:100]


def test_the_job_passes_its_own_pass_marks(job_run, monkeypatch):
    _, summary, small = job_run
    monkeypatch.setitem(STEPS, "gold2", small)
    assert launch.problems("gold2", summary) == []


@pytest.mark.parametrize(
    "key, value",
    [
        ("status", "CHECKS_FAILED"),
        ("practice", {"ok": False}),
        ("practice", "missing"),
        ("silver_rows_held_back", 3),
        ("silver_rows_held_back", None),
        ("silver_rows_held_back", "missing"),
        ("build_again", {"kind": "new", "filled": ["account_activity"], "same_rows": False}),
        ("build_again", "missing"),
        ("build", {"rows": {}}),
        ("build", "missing"),
        ("checks", {"run": 5, "failed": ["BLOCK x"]}),
        ("checks", {"run": 0, "failed": []}),
        ("checks", "missing"),
        ("second_calculator", {"rows": 10, "failed": ["BLOCK y"]}),
        ("second_calculator", {"rows": 0, "failed": []}),
        ("second_calculator", "missing"),
        ("cut_off", {"rows": 0, "failed": []}),
        ("cut_off", {"rows": 4, "failed": ["BLOCK z"]}),
        ("cut_off", "missing"),
        ("silver_unchanged", False),
        ("silver_unchanged", "missing"),
        ("audit_events", 0),
    ],
)
def test_a_bad_or_missing_result_is_not_a_success(job_run, monkeypatch, key, value):
    _, summary, small = job_run
    monkeypatch.setitem(STEPS, "gold2", small)
    changed = dict(summary)
    if value == "missing":
        del changed[key]
    else:
        changed[key] = value
    assert launch.problems("gold2", changed)


def test_a_wrong_total_is_not_a_success(job_run, monkeypatch):
    _, summary, small = job_run
    wrong = {"tables": 18, "rows": {**small["rows"], "account_window": 1}}
    monkeypatch.setitem(STEPS, "gold2", wrong)
    assert launch.problems("gold2", summary) == ["the totals are not the expected ones"]


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE \"{results}\" SET rows_failed = 2 WHERE rule_id = 'rows_held_in_quarantine'",
        "UPDATE \"{runs}\" SET run_status = 'FAILED'",
        "DELETE FROM \"{results}\" WHERE rule_id = 'rows_held_in_quarantine'",
    ],
)
def test_gold_is_not_built_from_incomplete_or_unknown_silver(silver_data, tmp_path, damage):
    spark = from_silver(silver_data, tmp_path)
    for name in ("data_quality_result", "pipeline_run"):
        for change in ("UPDATE", "DELETE"):
            spark.db.execute(f'DROP TRIGGER IF EXISTS "{GOLD.record(name)} no {change}"')
    spark.db.execute(damage.format(results=GOLD.record("data_quality_result"), runs=GOLD.record("pipeline_run")))
    summary = job.main(["--step", "gold2"], spark=spark)
    assert summary["status"] == "SILVER_INCOMPLETE" and "build" not in summary
    assert not any(s.startswith(f"INSERT INTO {CATALOG}.gold.") for s in spark.statements)
    assert launch.problems("gold2", summary)


def test_the_job_stops_before_the_real_build_if_the_practice_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(practice, "expected", lambda: [("account_window", "A1", "2026-05-01", "tx_count_1d", 99)])
    spark = GoldSpark(tmp_path)
    summary = job.main(["--step", "gold2"], spark=spark)
    assert summary["status"] == "PRACTICE_FAILED" and "build" not in summary
    assert not any(s.startswith(f"INSERT INTO {CATALOG}.gold.") for s in spark.statements)


def test_a_failed_build_is_recorded_as_failed_and_raised(silver_data, tmp_path, monkeypatch):
    spark = from_silver(silver_data, tmp_path)
    real = load.build

    def build(session, run_sql, places, run_id, now, say=lambda message: None):
        """Fails on the real build only; the practice goes through."""
        if places == GOLD:
            raise RuntimeError("stopped")
        return real(session, run_sql, places, run_id, now, say)

    monkeypatch.setattr(load, "build", build)
    with pytest.raises(RuntimeError, match="stopped"):
        job.main(["--step", "gold2"], spark=spark)
    run_sql = runner(spark)
    runs = run_sql(f"SELECT `run_status` FROM {GOLD.record('pipeline_run')} WHERE `layer` = 'GOLD'")
    assert [r["run_status"] for r in runs] == ["FAILED"] and bronze_audit.verify(run_sql, GOLD, STREAM) == (1, 0)


# ── the launcher ──
@pytest.fixture
def no_network(monkeypatch):
    """Makes any network use fail the test."""

    def refuse(*args, **kwargs):
        """Refuses."""
        raise AssertionError("the network was used")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def forbidden_client():
    """No client may be made."""
    raise AssertionError("a Databricks client was created")


def test_showing_the_plan_uses_no_network_and_no_secret(no_network, capsys):
    assert launch.main(["show"], client_factory=forbidden_client) == 0
    assert "gold/job.py" in capsys.readouterr().out


def test_nothing_happens_without_the_confirmation_flag(no_network, tmp_path, capsys):
    record = tmp_path / "runs.json"
    assert launch.main(["run", "--step", "gold2"], client_factory=forbidden_client, record=record) == 2
    assert "Nothing was done" in capsys.readouterr().out and not record.exists()


def test_the_run_request_is_one_time_and_names_no_secret():
    body = launch.run_request("/Workspace/x", "gold2", "abc", 1, "standard")
    task = body["tasks"][0]
    assert task["max_retries"] == 0 and task["disable_auto_optimization"] is True
    assert task["spark_python_task"]["python_file"] == "/Workspace/x/aml_platform/gold/job.py"
    assert task["spark_python_task"]["parameters"] == ["--root", "/Workspace/x", "--step", "gold2", "--code-version", "abc"]
    assert "secret" not in json.dumps(body) and "schedule" not in json.dumps(body)
    assert launch.TIMEOUT_SECONDS < shared.POLL_SECONDS * launch.POLLS
    assert "aml_platform/gold/job.py" in shared.files_to_upload()


def test_a_gold_run_may_take_two_hours_and_is_watched_longer():
    assert launch.TIMEOUT_SECONDS == 7200
    assert launch.run_request("/Workspace/x", "gold2", "abc", 1, "standard")["timeout_seconds"] == 7200
    assert shared.POLL_SECONDS * launch.POLLS >= launch.TIMEOUT_SECONDS + 600


def test_gold_keeps_its_own_record_of_runs():
    assert launch.RECORD.name == "databricks_gold_runs.json" and launch.RECORD != shared.RECORD


class FakeDatabricks:
    """Plays Databricks' web interface and remembers what was asked."""

    def __init__(self, log="", state=("TERMINATED", "SUCCESS", "")):
        """Input: the run's log and its end state."""
        self.log, self.state, self.requests = log, state, []

    def __enter__(self):
        """Output: itself."""
        return self

    def __exit__(self, *args):
        """Closes nothing."""
        return False

    def request(self, method, path, **kwargs):
        """Output: a canned answer."""
        self.requests.append((method, path, kwargs))
        body = {}
        if path.endswith("/Me"):
            body = {"userName": "someone@example.com"}
        elif path.endswith("/submit"):
            body = {"run_id": 11}
        elif path.endswith("/runs/get"):
            life, result, message = self.state
            body = {"state": {"life_cycle_state": life, "result_state": result, "state_message": message}, "tasks": [{"run_id": 22}]}
        elif path.endswith("/get-output"):
            body = {"logs": self.log}
        return type("Answer", (), {"status_code": 200, "json": lambda self: body})()

    def count(self, ending):
        """Output: how many requests went to a path ending like this."""
        return sum(path.endswith(ending) for _, path, _ in self.requests)


def silver_record(tmp_path, outcome="succeeded", step="verify"):
    """Output: a record of Silver runs with one line."""
    path = tmp_path / "silver.json"
    path.write_text(json.dumps([{"step": step, "outcome": outcome}]), encoding="utf-8")
    return path


def go(tmp_path, client, silver=None):
    """Output: the launcher's exit code for a run of the Gold step."""
    return launch.main(
        ["run", "--step", "gold2", "--yes-use-databricks"],
        client_factory=lambda: client,
        record=tmp_path / "runs.json",
        silver_record=silver or silver_record(tmp_path),
        sleep=lambda seconds: None,
    )


def log_of(summary) -> str:
    """Output: a run log holding this summary."""
    return f"AML_SUMMARY_BEGIN\n{json.dumps(summary, default=str)}\nAML_SUMMARY_END"


def test_a_good_run_is_submitted_once_and_recorded(tmp_path, job_run, monkeypatch):
    monkeypatch.setitem(STEPS, "gold2", job_run[2])
    client = FakeDatabricks(log=log_of(job_run[1]))
    assert go(tmp_path, client) == 0
    assert client.count("/submit") == 1 and client.count("/secrets/list") == 0
    saved = json.loads((tmp_path / "runs.json").read_text(encoding="utf-8"))
    assert [r["outcome"] for r in saved] == ["succeeded"]
    assert go(tmp_path, client) == 2 and client.count("/submit") == 1  # already succeeded


@pytest.mark.parametrize("outcome, step", [("failed", "verify"), ("checks_failed", "verify"), ("succeeded", "silver")])
def test_gold_does_not_start_until_silver_passed_its_value_check(tmp_path, outcome, step):
    client = FakeDatabricks()
    assert go(tmp_path, client, silver_record(tmp_path, outcome, step)) == 2
    assert client.requests == []


def test_the_stage_a_run_does_not_block_the_new_step():
    launch.check_allowed([{"step": "gold", "outcome": "succeeded"}], "gold2", [{"step": "verify", "outcome": "succeeded"}])


def reviewed_record() -> list[dict]:
    """Output: the record as it stood when the owner allowed one more run."""
    first, second = launch.OWNER_REVIEWED
    return [
        {"step": "gold", "outcome": "succeeded", "run_id": 1},
        {"step": "gold2", "outcome": "failed", "run_id": first},
        {"step": "gold2", "outcome": "checks_failed", "run_id": second},
    ]


SILVER_OK = [{"step": "verify", "outcome": "succeeded"}]


def test_the_owner_let_one_more_run_past_the_two_reviewed_ones():
    launch.check_allowed(reviewed_record(), "gold2", SILVER_OK)


@pytest.mark.parametrize("outcome", ["failed", "unverified", "checks_failed", "quota", "unknown", "submitted"])
def test_any_further_run_that_does_not_succeed_locks_the_launcher_again(outcome):
    record = [*reviewed_record(), {"step": "gold2", "outcome": outcome, "run_id": 7}]
    with pytest.raises(shared.LaunchError):
        launch.check_allowed(record, "gold2", SILVER_OK)


def test_a_failed_check_in_a_run_nobody_reviewed_still_blocks():
    with pytest.raises(shared.LaunchError, match="checks did not pass"):
        launch.check_allowed([{"step": "gold2", "outcome": "checks_failed", "run_id": 7}], "gold2", SILVER_OK)


def test_a_successful_run_after_the_review_is_not_repeated():
    record = [*reviewed_record(), {"step": "gold2", "outcome": "succeeded", "run_id": 7}]
    with pytest.raises(shared.LaunchError, match="already succeeded"):
        launch.check_allowed(record, "gold2", SILVER_OK)


def test_two_failed_runs_stop_any_further_one(tmp_path):
    record = [{"step": "gold2", "outcome": "failed"}] * shared.MAX_FAILED_RUNS
    with pytest.raises(shared.LaunchError, match="limit"):
        launch.check_allowed(record, "gold2", [{"step": "verify", "outcome": "succeeded"}])


def test_a_run_with_a_doubtful_end_blocks_the_next(tmp_path):
    for outcome in shared.BLOCKING:
        with pytest.raises(shared.LaunchError):
            launch.check_allowed([{"step": "gold2", "outcome": outcome}], "gold2", [{"step": "verify", "outcome": "succeeded"}])


def test_a_run_still_going_is_watched_longer_than_other_runs(tmp_path):
    client = FakeDatabricks(state=("RUNNING", None, ""))
    assert go(tmp_path, client) == 1 and client.count("/runs/get") == launch.POLLS > shared.MAX_POLLS


def test_near_limit_deposits_are_counted_over_7_30_and_90_days_by_hand(copy):
    _, run_sql, build = copy
    # A1 had an 8,000 cash deposit on 1 May and a 7,500 one on 12 May: both just under the limit
    ask = lambda day: run_sql(
        "SELECT `near_cash_count_7d` AS d7, `near_cash_count_30d` AS d30, `near_cash_count_90d` AS d90 "
        f"FROM {PRACTICE.table('account_window')} WHERE `account_id` = 'A1' AND `as_of_date` = '{day}' "
        f"AND `_gold_build` = {build}"
    )[0]
    assert dict(ask("2026-05-01")) == {"d7": 1, "d30": 1, "d90": 1}
    assert dict(ask("2026-05-02")) == {"d7": 1, "d30": 1, "d90": 1}
    assert dict(ask("2026-05-12")) == {"d7": 1, "d30": 2, "d90": 2}
    assert dict(ask("2026-05-31")) == {"d7": 0, "d30": 1, "d90": 2}  # 1 May is exactly 30 days back: out; 12 May is 19 days back: out of 7


def test_adding_a_column_to_an_existing_gold_table_keeps_its_rows_and_columns(copy):
    spark, run_sql, _ = copy
    full = PRACTICE.table("account_window")
    before = run_sql(f"SELECT count(*) AS n FROM {full}")[0]["n"]
    names = [n for n, _ in spark.columns[full]]
    # a table as an earlier version made it: without the new columns
    spark.db.execute(f'ALTER TABLE "{full}" RENAME COLUMN "near_cash_count_30d" TO "old_30d"')
    spark.columns[full] = [(n if n != "near_cash_count_30d" else "old_30d", k) for n, k in spark.columns[full]]
    wanted = schema.description("account_window")[0]
    assert tables.add_missing_columns(run_sql, full, wanted) == 1
    assert run_sql(f"SELECT count(*) AS n FROM {full}")[0]["n"] == before  # no row lost
    assert {n for n, _ in spark.columns[full]} == {*names, "old_30d"}  # nothing dropped, one column added
    assert tables.add_missing_columns(run_sql, full, wanted) == 0  # nothing more to add the second time


def test_the_recorded_run_keeps_its_numbers_and_the_new_step_differs_only_by_the_added_columns():
    old, new = STEPS["gold2"]["rows"], STEPS["gold3"]["rows"]
    assert old["feature_catalog"] == 434  # what the run that succeeded in Databricks measured
    assert {k: v for k, v in new.items() if k != "feature_catalog"} == {k: v for k, v in old.items() if k != "feature_catalog"}
    assert new["feature_catalog"] - old["feature_catalog"] == 6  # two counts in each window table and in the pattern values


def test_the_pass_marks_are_those_measured_in_the_rehearsal():
    assert STEPS["gold3"]["tables"] == len(schema.tables())
    rows = STEPS["gold3"]["rows"]
    assert set(rows) == {t.name for t in schema.tables()} and rows["feature_catalog"] == len(schema.catalog_rows())
    assert rows["customer_profile"] == rows["customer_sensitive_profile"]
    assert rows["transaction_indicator"] < rows["account_activity"]
    assert rows["account_window"] == rows["account_features_daily"] == rows["account_behaviour_daily"]
    assert rows["customer_window"] == rows["customer_features_daily"] == rows["customer_behaviour_daily"]


# ── C-092 / D-163: matching payments to sessions must start from the payments, in the proof as in the build ──
def session_match_plan(folder, statements) -> list[str]:
    """Input: a folder and the statements a run would send. Output: SQLite's plan for the working table that matches
    payments to online sessions, on empty tables indexed as a restored stand-in is. Only views are created, and nothing
    is read: it is a plan, not a timing.
    """
    spark = GoldSpark(folder)
    tables.provision(runner(spark), GOLD, SILVER_READ)
    for full in list(spark.columns):
        spark.index(full)
    for statement in statements:
        found = re.fullmatch(r"CREATE OR REPLACE TEMP VIEW (\w+) AS (SELECT .*)", statement, re.DOTALL)
        if not found:
            continue
        if found[1] == "gold_ti_session":
            plan = spark.db.execute("EXPLAIN QUERY PLAN " + spark._translate(found[2])).fetchall()
            return [row[-1] for row in plan if row[-1].startswith(("SCAN", "SEARCH"))]
        spark._answer(statement)
    raise AssertionError("no statement makes gold_ti_session")


@pytest.mark.parametrize("run", ["past-day proof", "ordinary build"])
def test_the_session_match_starts_from_the_payments_and_looks_each_session_up_by_its_id(tmp_path, run):
    if run == "past-day proof":
        sent = []
        checks.cut_off(lambda q: sent.append(q) or [{"n": 1, "missing": 0, "extra": 0}], GOLD, 1, "2026-05-31")
    else:
        steps, _ = indicators.transaction_indicator_views(GOLD, 1)
        sent = [f"CREATE OR REPLACE TEMP VIEW {name} AS {query}" for name, query in steps]
    plan = session_match_plan(tmp_path, sent)
    assert plan[0].startswith("SCAN t"), plan  # the payments, not the customers
    assert any("digital_session" in line and "(session_id=?)" in line for line in plan), plan
    assert not any("(direction=?)" in line for line in plan), plan  # never all payments out for each session
