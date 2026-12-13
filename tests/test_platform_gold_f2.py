"""Gold F2 group 4a (D-161): flow links and paths, rolling and burst signals, behavioural baselines and peer groups.

The values the practice world should give are worked out by hand in the comments, from the payments in
aml_platform/gold/practice.py. The second calculator and the past-day proof are run against it, and each is shown to
fail when a stored value is damaged.
"""

import ast
import hashlib
import random
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from aml_platform import migrations, proofmatrix
from aml_platform.dryrun import content_hash
from aml_platform.gold import FORBIDDEN_COLUMNS, SILVER_READ, f2, load, local, practice
from aml_platform.gold import checks as f1_checks
from aml_platform.gold import schema as f1_schema
from aml_platform.gold import tables as f1_tables
from aml_platform.gold.f2 import baselines, build, checks, flows, reference, schema, signals, source
from aml_platform.gold.f2.source import Activity
from aml_platform.gold.local import GoldSpark
from aml_platform.migrations import MigrationError
from aml_platform.migrations.versions import MIGRATIONS
from tests.test_platform_gold import NOW, PRACTICE, practised, runner

SOURCE = Path(f2.__file__).parent


def migrate(spark, run_sql) -> None:
    """Applies the migrations, as the F2 build requires: M003 makes the F2 tables and M004 adds the peer columns."""
    assert migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS, NOW) == ["M001", "M002", "M003", "M004"]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """The practice world with F1 built and then F2 built from it: (session, runner, F1 build, F2 build, F2 summary)."""
    spark, verdict = practised(tmp_path_factory.mktemp("f2"))
    run_sql = runner(spark)
    migrate(spark, run_sql)
    f1_build = verdict["build"]["build"]
    summary = build.build(spark, run_sql, PRACTICE, f1_build, "F2_TEST", NOW)
    folder = tmp_path_factory.mktemp("f2_saved")
    local.save(spark, folder)
    return spark, run_sql, f1_build, summary["build"], summary, folder


@pytest.fixture
def fresh(world, tmp_path):
    """A private copy of the built world, for tests that damage it: (session, runner, F1 build, F2 build, summary)."""
    spark = GoldSpark(tmp_path)
    local.restore(spark, world[5])
    return spark, runner(spark), world[2], world[3], world[4]


def rows(world, table: str, where: str = "1 = 1") -> list[dict]:
    """Output: this F2 build's rows of a table."""
    return world[1](f"SELECT * FROM {PRACTICE.table(table)} WHERE `_gold_build` = {world[3]} AND {where}")


def activity_row(txn, account, out, ts, day, kind, dollars, rec, **more) -> dict:
    """Output: a row of F1's account_activity as the builder reads it."""
    base = {
        "transaction_id": txn, "account_id": account, "direction": "OUT" if out else "IN", "event_ts": ts, "event_date": day,
        "transaction_type": kind, "amount_usd": dollars, "other_account_id": None, "other_counterparty_id": None,
        "location_id": None, "is_cash": 0, "is_reversal": 0, "transaction_status": "COMPLETED", "recorded_date": rec,
        "reversed_recorded_date": None, "quiet_days_before": None, "party_first_date": None,
    }
    return {**base, **more}


# ── the tables and what may not go into them ──
def test_the_seven_tables_are_described_once_and_are_not_f1_tables():
    assert [t.name for t in schema.tables()] == [
        "flow_link", "flow_path", "flow_path_hop", "signal_account_daily", "signal_customer_daily",
        "baseline_metric_daily", "baseline_peer_daily",
    ]
    assert not {t.name for t in schema.tables()} & {t.name for t in f1_schema.tables()}
    for t in schema.tables():
        names = [c.name for c in t.columns]
        assert len(names) == len(set(names)) and set(t.key) <= set(names) and "feature_set_version" in names


def test_the_volume_columns_for_the_ablation_exist_in_the_tables():
    for name, columns in schema.VOLUME_COLUMNS.items():
        assert set(columns) <= {c.name for c in schema.table(name).columns}, name


def test_the_catalog_holds_one_row_for_every_column():
    assert len(schema.catalog_rows()) == sum(len(t.columns) for t in schema.tables())
    assert {r["feature_set_version"] for r in schema.catalog_rows()} == {"F2"}


def test_the_f2_code_reads_only_allowed_silver_tables_and_no_forbidden_column_or_answer_key():
    for path in SOURCE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for name in re.findall(r"silver_table\(\s*['\"](\w+)['\"]", text):
            assert name in SILVER_READ, (path.name, name)
        for column in FORBIDDEN_COLUMNS:
            assert f"`{column}`" not in text and f"'{column}'" not in text, (path.name, column)
        for word in ("ground_truth", "eval.", "scenario", "answer_key"):
            assert word not in text, (path.name, word)


# ── flow links, worked by hand ──
def test_flow_links_put_money_out_down_to_the_oldest_money_in_that_is_not_too_old(world):
    # A1: 8,000 cash in (P01, 1 May 10:00). P02 3,000 out at 20:00: 10 hours. P03 1,000 out on 2 May 09:00: 23 hours.
    # P09 200 out on 7 May 09:00: 143 hours (inside 168). All three are put down to P01, the oldest money in.
    a1 = {(r["in_transaction_id"], r["out_transaction_id"]): (float(r["matched_amount_usd"]), r["delay_hours"]) for r in rows(world, "flow_link", "account_id = 'A1'")}
    assert a1 == {("P01", "P02"): (3000.0, 10.0), ("P01", "P03"): (1000.0, 23.0), ("P01", "P09"): (200.0, 143.0)}
    # A3: R03 1,000 out on 20 May takes R01 (96 hours old), not Q01 or Q02 (more than 168 hours old); R04 400 takes the
    # rest of R01 (124 hours); R05 700 cannot take R01 (192 hours) so it takes R02 (144 hours).
    a3 = {(r["in_transaction_id"], r["out_transaction_id"]): (float(r["matched_amount_usd"]), r["delay_hours"]) for r in rows(world, "flow_link", "account_id = 'A3'")}
    assert a3 == {("R01", "R03"): (1000.0, 96.0), ("R01", "R04"): (400.0, 124.0), ("R02", "R05"): (700.0, 144.0)}


def test_a_link_is_dated_by_the_day_the_payment_out_was_recorded(world):
    day = {r["out_transaction_id"]: r["as_of_date"] for r in rows(world, "flow_link", "account_id = 'A1'")}
    assert day == {"P02": "2026-05-01", "P03": "2026-05-03", "P09": "2026-05-07"}  # P03 was recorded on 3 May


def test_no_money_is_matched_twice_and_the_outside_party_is_named(world):
    links = rows(world, "flow_link")
    by_in: dict = {}
    for r in links:
        by_in[(r["account_id"], r["in_transaction_id"])] = by_in.get((r["account_id"], r["in_transaction_id"]), 0) + float(r["matched_amount_usd"])
    assert by_in[("A1", "P01")] <= 8000 and by_in[("A3", "R01")] == 1400
    assert {(r["out_transaction_id"], r["out_party_type"], r["out_party_id"]) for r in links if r["account_id"] == "A1"} == {
        ("P02", "COUNTERPARTY", "CP1"), ("P03", "ACCOUNT", "A2"), ("P09", "ACCOUNT", "A4")}


def test_money_in_recorded_after_a_payment_out_is_never_matched_to_it():
    out = activity_row("O1", "X", True, "2026-05-02 10:00:00", "2026-05-02", "WIRE", 100.0, "2026-05-02", other_counterparty_id="C")
    early = activity_row("I1", "X", False, "2026-05-02 08:00:00", "2026-05-02", "WIRE", 100.0, "2026-05-04")  # recorded 2 days later
    assert flows.links_of_account(Activity([out, early]).by_account["X"]) == []
    on_time = {**early, "recorded_date": "2026-05-02"}
    assert [(k.into, k.out) for k in flows.links_of_account(Activity([out, on_time]).by_account["X"])] == [("I1", "O1")]


def test_a_late_recorded_payment_never_changes_a_link_made_before_it():
    base = [
        activity_row("I1", "X", False, "2026-05-01 08:00:00", "2026-05-01", "WIRE", 100.0, "2026-05-01"),
        activity_row("O1", "X", True, "2026-05-01 12:00:00", "2026-05-01", "WIRE", 60.0, "2026-05-01", other_counterparty_id="C"),
    ]
    late = activity_row("I0", "X", False, "2026-04-30 08:00:00", "2026-04-30", "WIRE", 100.0, "2026-05-09")  # older, recorded very late
    before = flows.links_of_account(Activity(base).by_account["X"])
    after = flows.links_of_account(Activity([*base, late]).by_account["X"])
    assert before == after and [(k.into, k.out) for k in after] == [("I1", "O1")]


def test_a_payment_out_takes_several_payments_in_oldest_first_and_stops_at_168_hours():
    rows_ = [
        activity_row("I1", "X", False, "2026-05-01 00:00:00", "2026-05-01", "WIRE", 30.0, "2026-05-01"),
        activity_row("I2", "X", False, "2026-05-02 00:00:00", "2026-05-02", "WIRE", 30.0, "2026-05-02"),
        activity_row("I3", "X", False, "2026-05-08 01:00:00", "2026-05-08", "WIRE", 50.0, "2026-05-08"),
        activity_row("O1", "X", True, "2026-05-08 02:00:00", "2026-05-08", "WIRE", 100.0, "2026-05-08", other_counterparty_id="C"),
    ]
    found = flows.links_of_account(Activity(rows_).by_account["X"])
    # I1 is 170 hours old: too old. I2 (146 hours) gives 30, I3 (1 hour) gives 50; 20 of the payment out stays unmatched.
    assert [(k.into, k.cents) for k in found] == [("I2", 3000), ("I3", 5000)]


# ── paths ──
def test_paths_follow_links_from_a_payment_nothing_else_produced(world):
    paths = {r["path_id"]: r for r in rows(world, "flow_path")}
    hops = {}
    for h in rows(world, "flow_path_hop"):
        hops.setdefault(h["path_id"], []).append((h["hop_index"], h["transaction_id"]))
    found = {tuple(t for _, t in sorted(v)): paths[k]["path_type"] for k, v in hops.items()}
    # A path is typed by what was known on the day its last payment was recorded: P01 had one way on by 1 May (P02),
    # two by 3 May (P03) and three by 7 May (P09), so the same start is a chain, then a split.
    assert found == {
        ("P01", "P02"): "CHAIN", ("P01", "P03"): "SPLIT", ("P01", "P09"): "SPLIT",
        ("P01", "P03", "P04"): "CYCLE",  # A1 -> A2 -> A1: the money came back
        ("R01", "R03"): "CHAIN", ("R01", "R04"): "SPLIT", ("R02", "R05"): "CHAIN",
    }
    cycle = next(p for k, p in paths.items() if len(hops[k]) == 3)
    assert (cycle["hops"], float(cycle["start_amount_usd"]), float(cycle["end_amount_usd"]), cycle["retained_share"]) == (3, 8000.0, 900.0, 0.8875)
    assert cycle["distinct_accounts"] == 2 and cycle["total_hours"] == 71.0  # P01 1 May 10:00 to P04 4 May 09:00


def test_a_path_never_has_more_than_four_payments_and_a_start_with_too_many_paths_is_flagged():
    def link(a, i, o, day=1):
        return flows.Link(a, day, i, o, 100, 1.0, "ACCOUNT", "Z")

    chain = [link("A", "T1", "T2"), link("B", "T2", "T3"), link("C", "T3", "T4"), link("D", "T4", "T5"), link("E", "T5", "T6")]
    found = flows.enumerate_paths(chain)
    assert [([k.out for k in c], cut) for c, cut in found] == [(["T2"], False), (["T2", "T3"], False), (["T2", "T3", "T4"], False)]
    fan = [link(f"A{n}", "S", f"O{n:03d}") for n in range(flows.PATHS_PER_START + 5)]
    found = flows.enumerate_paths(fan)
    assert len(found) == flows.PATHS_PER_START and all(cut for _, cut in found)


# ── the account signals, worked by hand for A1 on 7 May ──
def test_a1_on_7_may_has_the_hand_worked_signals(world):
    r = rows(world, "signal_account_daily", "account_id = 'A1' AND as_of_date = '2026-05-07'")[0]
    # Seven-day and 14-day windows hold P01, P02, P12, P03 (recorded 3 May), P04 and P09: six payments; the last 3 days
    # hold only P09. Money in over 14 days 8,000 + 100 + 900; out 3,000 + 1,000 + 200.
    assert (r["tx_count_3d"], r["tx_count_14d"], float(r["in_usd_14d"]), float(r["out_usd_14d"])) == (1, 6, 9000.0, 4200.0)
    assert (float(r["in_usd_3d"]), float(r["out_usd_3d"])) == (0.0, 200.0)
    assert (r["near_cash_count_3d"], r["near_cash_count_14d"], r["max_near_cash_in_any_7d_90d"]) == (0, 1, 1)  # P01, 8,000
    assert r["tx_burst_ratio_7d_90d"] == pytest.approx(90 / 7)  # 6 payments against 6 * 7 / 90
    assert (r["peak_day_tx_count_30d"], r["active_days_30d"], r["round_amount_share_30d"]) == (2, 4, 1.0)
    assert r["cash_gap_cv_90d"] is None  # two deposits only
    # 4,000 of the 9,000 in left within 24 and 72 hours, 4,200 within 7 days
    assert r["forwarded_share_24h"] == pytest.approx(4000 / 9000) and r["forwarded_share_72h"] == pytest.approx(4000 / 9000)
    assert r["forwarded_share_7d"] == pytest.approx(4200 / 9000) and r["retained_share_30d"] == pytest.approx(1 - 4200 / 9000)
    assert (r["dwell_p25_hours_30d"], r["dwell_p50_hours_30d"], r["dwell_p75_hours_30d"]) == (10.0, 10.0, 23.0)
    assert r["forwarded_to_top_party_share_30d"] == pytest.approx(3000 / 4200)
    assert r["net_flow_ratio_30d"] == pytest.approx(4800 / 13200)
    assert r["new_payee_value_share_30d"] == pytest.approx(1.0) and r["new_payer_value_share_30d"] == pytest.approx(0.1)  # A2's 900
    assert (r["distinct_new_payees_7d"], r["distinct_new_payers_7d"], r["first_time_payee_large_count_30d"]) == (3, 1, 0)
    assert r["bank_new_counterparty_share_30d"] == 0.0  # CP1 was known to the bank since 2020
    assert (r["dormant_days_before_activity"], r["max_record_lag_days_30d"], r["late_recorded_share_30d"]) == (2, 1, 0.0)
    assert r["complete_30d"] in (0, False, "false") and r["complete_90d"] in (0, False, "false")


def test_a_first_payment_to_a_new_payee_is_large_only_against_the_accounts_own_history():
    day = lambda n: f"2026-05-{n:02d}"
    history = [activity_row(f"H{n}", "X", True, f"{day(n)} 09:00:00", day(n), "WIRE", 400.0, day(n), other_counterparty_id="OLD", party_first_date=day(1)) for n in range(1, 8)]
    big = activity_row("N1", "X", True, f"{day(10)} 09:00:00", day(10), "WIRE", 1500.0, day(10), other_counterparty_id="NEW", party_first_date=day(10))
    small = activity_row("N2", "X", True, f"{day(10)} 10:00:00", day(10), "WIRE", 999.0, day(10), other_counterparty_id="NEW2", party_first_date=day(10))
    second = activity_row("N3", "X", True, f"{day(11)} 09:00:00", day(11), "WIRE", 5000.0, day(11), other_counterparty_id="NEW", party_first_date=day(10))
    a = Activity([*history, big, small, second])
    events, days = a.events("X")
    day_no = source.day_number(day(11))
    ok = [e for e in source.window(events, days, day_no, 90) if source.usable(e, day_no)]
    w30 = [e for e in ok if e.day > day_no - 30]
    # median of the earlier payments is 400 so the bar is max(1,000, 1,200): N1 (1,500) is large; N2 (999) is not; N3 is
    # not a first payment; the seven old payments went to a payee dealt with before
    assert signals.large_first_payments(w30, ok, day_no) == 1


def test_burst_and_cash_regularity_use_the_right_windows():
    def deposit(n, day, cents_):
        return activity_row(f"D{n}", "X", False, f"{day} 10:00:00", day, "CASH_DEPOSIT", cents_, day, is_cash=1)

    # five near-limit deposits, one every 3 days, then a long quiet: regular gaps -> cv 0; three of them inside any 7 days
    days = ["2026-05-01", "2026-05-04", "2026-05-07", "2026-05-10", "2026-05-13"]
    a = Activity([deposit(i, d, 8000.0) for i, d in enumerate(days)])
    row = signals.account_row(source.day_number("2026-05-13"), "X", a, signals.Links([]), source.Silver({}, {}, {}, {}, {}, {}, {}, {}))
    assert row["cash_gap_cv_90d"] == pytest.approx(0.0) and row["max_near_cash_in_any_7d_90d"] == 3
    assert row["near_cash_count_14d"] == 5 and row["near_cash_count_3d"] == 1
    uneven = Activity([deposit(i, d, 100.0) for i, d in enumerate(["2026-05-01", "2026-05-02", "2026-05-03", "2026-05-20"])])
    row = signals.account_row(source.day_number("2026-05-20"), "X", uneven, signals.Links([]), source.Silver({}, {}, {}, {}, {}, {}, {}, {}))
    assert row["cash_gap_cv_90d"] > 1.0 and row["tx_burst_ratio_7d_90d"] == pytest.approx(1 / (4 * 7 / 90))


def test_a_weighted_quantile_is_the_first_value_where_the_weight_so_far_reaches_the_share():
    pairs = [(1.0, 10), (2.0, 10), (3.0, 20)]
    assert [signals.weighted_quantile(pairs, q) for q in (0.25, 0.5, 0.51, 1.0)] == [1.0, 2.0, 3.0, 3.0]
    assert signals.weighted_quantile([], 0.5) is None


# ── baselines ──
def baseline_world(daily_payments: dict[int, int], first: str = "2026-01-01", days: int = 200):
    """Output: (activity, ownership, silver) for one customer C with one account X that pays `daily_payments` payments of
    100 dollars each day (a day number counted from `first`; the default is none).
    """
    start = source.day_number(first)
    rows_ = []
    for n in range(days):
        day = date.fromordinal(start + n).isoformat()
        for k in range(daily_payments.get(n, 0)):
            rows_.append(activity_row(f"T{n}_{k}", "X", True, f"{day} 1{k % 10}:00:00", day, "WIRE", 100.0, day, other_counterparty_id="P"))
    holders = [{"account_id": "X", "customer_id": "C", "holder_role": "PRIMARY", "valid_from": first, "valid_to": None}]
    return Activity(rows_), source.Ownership(holders)


def test_a_steady_customer_has_a_zero_spread_so_only_a_change_is_scored():
    steady = {n: 1 for n in range(200)}
    activity, owners = baseline_world(steady)
    day = source.day_number("2026-01-01") + 199
    rows_ = {r["metric_code"]: r for r in baselines.customer_rows(day, "C", activity, owners)}
    r = rows_["TX_COUNT"]
    assert (r["value_30d"], r["base_median"], r["base_mad"], r["maturity"]) == (30.0, 30.0, 0.0, "MATURE")
    assert r["robust_z"] is None and r["baseline_windows"] == 18  # nothing to say when it equals the middle
    busy = {**steady, **{n: 2 for n in range(175, 200)}}
    activity, owners = baseline_world(busy)
    r = {r["metric_code"]: r for r in baselines.customer_rows(day, "C", activity, owners)}["TX_COUNT"]
    assert r["value_30d"] > 30 and r["robust_z"] == baselines.ROBUST_CAP  # no spread and above: the cap


def test_a_baseline_uses_only_windows_inside_the_customers_history_and_says_how_young_it_is():
    activity, owners = baseline_world({n: 1 for n in range(200)}, days=200)
    first = source.day_number("2026-01-01")
    for age, maturity, windows in ((20, "NONE", 0), (45, "NONE", 0), (60, "YOUNG", 1), (100, "YOUNG", 6), (120, "MATURE", 9), (199, "MATURE", 18)):
        r = {x["metric_code"]: x for x in baselines.customer_rows(first + age, "C", activity, owners)}["TX_COUNT"]
        assert (r["maturity"], r["baseline_windows"]) == (maturity, windows), age
        assert r["history_days"] == max(0, age - 30)
        if windows == 0:
            assert r["robust_z"] is None and r["base_median"] is None


def test_the_robust_score_is_cut_and_a_flat_baseline_is_handled():
    assert baselines.robust_z(5.0, 3.0, 1.0) == pytest.approx(2.0 / 1.4826)
    assert baselines.robust_z(1000.0, 3.0, 1.0) == 10.0 and baselines.robust_z(-1000.0, 3.0, 1.0) == -10.0
    assert baselines.robust_z(3.0, 3.0, 0.0) is None and baselines.robust_z(4.0, 3.0, 0.0) == 10.0
    assert baselines.robust_z(1.0, None, None) is None
    assert baselines.spread([1.0, 2.0, 9.0]) == (2.0, 1.0)


def test_a_peer_group_that_is_too_small_is_widened_until_it_has_twenty_members():
    silver = source.Silver({}, {f"C{n}": "BUSINESS" for n in range(40)}, {f"C{n}": 0 for n in range(40)},
                           {f"C{n}": "SOFTWARE" if n < 25 else "PARKING" for n in range(40)}, {}, {}, {}, {})
    chains = {f"C{n}": baselines.peer_chain(f"C{n}", 800, silver) for n in range(40)}
    assert chains["C0"] == ["BUSINESS|SOFTWARE|TENURE_OVER_365", "BUSINESS|SOFTWARE", "BUSINESS"]
    group = baselines.assign_peers(chains)
    assert {group[f"C{n}"] for n in range(25)} == {"BUSINESS|SOFTWARE|TENURE_OVER_365"}  # 25 members: kept narrow
    assert {group[f"C{n}"] for n in range(25, 40)} == {"BUSINESS"}  # 15 parking firms: widened to all companies
    person = source.Silver({}, {"P": "INDIVIDUAL"}, {"P": 780}, {"P": None}, {}, {}, {}, {})
    assert baselines.peer_chain("P", 800, person) == ["INDIVIDUAL|TENURE_UNDER_90", "INDIVIDUAL"]


# ── the build ──
def test_the_build_fills_every_table_once_and_building_again_adds_nothing(world):
    spark, run_sql, f1_build, f2_build, summary, _ = world
    assert summary["kind"] == "new" and set(summary["rows"]) == {t.name for t in schema.tables()} and all(summary["rows"].values())
    again = build.build(spark, run_sql, PRACTICE, f1_build, "F2_AGAIN", NOW)
    assert (again["kind"], again["filled"], again["build"], again["rows"]) == ("done", [], f2_build, summary["rows"])


def test_f2_rows_are_one_for_one_with_the_f1_window_rows_and_carry_the_version(world):
    f1_accounts = world[1](f"SELECT count(*) AS n FROM {PRACTICE.table('account_window')} WHERE `_gold_build` = {world[2]}")[0]["n"]
    f1_customers = world[1](f"SELECT count(*) AS n FROM {PRACTICE.table('customer_window')} WHERE `_gold_build` = {world[2]}")[0]["n"]
    assert len(rows(world, "signal_account_daily")) == f1_accounts and len(rows(world, "signal_customer_daily")) == f1_customers
    assert len(rows(world, "baseline_metric_daily")) == 6 * f1_customers
    assert {r["feature_set_version"] for t in schema.tables() for r in rows(world, t.name)} == {"F2"}


def test_building_f2_leaves_every_f1_table_exactly_as_it_was(tmp_path):
    spark, verdict = practised(tmp_path)
    run_sql = runner(spark)
    migrate(spark, run_sql)
    f1_tables = f1_schema.tables()

    def digest():
        """Output: a hash of every F1 table's rows."""
        out = {}
        for t in f1_tables:
            data = run_sql(f"SELECT * FROM {PRACTICE.table(t.name)}")
            out[t.name] = hashlib.sha256(repr(sorted(map(repr, data))).encode()).hexdigest()
        return out

    before = digest()
    build.build(spark, run_sql, PRACTICE, verdict["build"]["build"], "F2_X", NOW)
    assert digest() == before


def test_a_build_follows_only_a_finished_f1_build(tmp_path):
    spark, _ = practised(tmp_path)
    migrate(spark, runner(spark))
    with pytest.raises(ValueError, match="has not succeeded"):
        build.build(spark, runner(spark), PRACTICE, 99, "F2_X", NOW)


def test_the_build_makes_no_table_and_refuses_where_m003_is_not_applied(tmp_path):
    spark, verdict = practised(tmp_path)
    run_sql = runner(spark)
    f1_build = verdict["build"]["build"]
    folder = PRACTICE.table("x").rsplit(".", 1)[0]
    f2_names = {t.name for t in schema.tables()} | {
        schema.LOG_NAME,
        schema.CATALOG_NAME,
        schema.SCRATCH_NAME,
    }

    def f2_tables() -> set[str]:
        """Output: which of the ten F2 tables exist."""
        return {r["tableName"] for r in run_sql(f"SHOW TABLES IN {folder}")} & f2_names

    with pytest.raises(MigrationError, match="apply the migrations"):
        build.build(spark, run_sql, PRACTICE, f1_build, "F2_X", NOW)
    assert f2_tables() == set()
    migrations.apply_next(spark, run_sql, PRACTICE, MIGRATIONS, "M001", NOW)
    with pytest.raises(MigrationError, match="apply the migrations"):
        build.build(spark, run_sql, PRACTICE, f1_build, "F2_X", NOW)  # M003 is still not applied
    assert f2_tables() == set()


# ── checks and the second calculator ──
def test_every_check_and_the_second_calculator_pass_on_the_practice_world(world):
    results, examples = checks.run(world[1], PRACTICE, world[3], world[2])
    assert examples == [] and [r.table + " " + r.rule_id for r in results if not r.passed] == []
    judged = {r.rule_id: r.rows_checked for r in results if r.rule_id == "second_calculator"}
    assert judged and all(r.rows_checked for r in results if r.rule_id == "second_calculator")


@pytest.mark.parametrize(
    "table, change, where",
    [
        ("signal_account_daily", "tx_count_14d = tx_count_14d + 1", "account_id = 'A1' AND as_of_date = '2026-05-07'"),
        ("signal_account_daily", "forwarded_share_7d = 0.99", "account_id = 'A1' AND as_of_date = '2026-05-07'"),
        ("signal_customer_daily", "late_recorded_share_30d = 0.5", "customer_id = 'C1' AND as_of_date = '2026-05-07'"),
        ("baseline_metric_daily", "value_30d = value_30d + 1", "customer_id = 'C1' AND metric_code = 'IN_USD' AND as_of_date = '2026-05-07'"),
        ("baseline_peer_daily", "peer_median = peer_median + 1", "metric_code = 'IN_USD'"),
        ("flow_link", "matched_amount_usd = matched_amount_usd + 1", "out_transaction_id = 'P02'"),
        ("flow_path", "hops = 4", "path_type = 'CYCLE'"),
    ],
)
def test_the_second_calculator_catches_a_damaged_value_in_each_table(fresh, table, change, where):
    spark, run_sql = fresh[0], fresh[1]
    spark.db.execute(f'UPDATE "{PRACTICE.table(table)}" SET {change} WHERE {where}')
    results, _ = checks.second_calculator(run_sql, PRACTICE, fresh[3])
    assert any(r.table == f"gold.{table}" and not r.passed for r in results)


def test_the_ordinary_checks_catch_money_matched_twice_and_a_link_to_a_payment_that_is_not_there(fresh):
    spark, run_sql = fresh[0], fresh[1]
    full = f'"{PRACTICE.table("flow_link")}"'
    spark.db.execute(f"UPDATE {full} SET matched_amount_usd = 99999 WHERE out_transaction_id = 'P02'")
    spark.db.execute(f"UPDATE {full} SET in_transaction_id = 'NOPE' WHERE out_transaction_id = 'P09'")
    failed = {r.rule_id for r in checks.ordinary(run_sql, PRACTICE, fresh[3], fresh[2]) if not r.passed}
    assert {"no_inflow_matched_beyond_its_amount", "in_payment_is_a_recorded_in_side_of_the_account"} <= failed


def test_the_past_day_proof_passes_on_days_with_links_and_month_ends_and_catches_a_look_ahead(world):
    run_sql, f1_build, f2_build = world[1], world[2], world[3]
    for day in ("2026-05-01", "2026-05-03", "2026-05-07", "2026-05-12", "2026-05-31"):
        results = checks.cut_off(run_sql, PRACTICE, f2_build, f1_build, day)
        assert [r.table for r in results if not r.passed] == [], day
    assert sum(r.rows_checked for r in checks.cut_off(run_sql, PRACTICE, f2_build, f1_build, "2026-05-03") if r.table == "gold.flow_link") == 1


def test_the_past_day_proof_catches_a_value_that_looks_ahead(fresh):
    spark, run_sql, f1_build, f2_build, _ = fresh
    full = f'"{PRACTICE.table("signal_account_daily")}"'
    spark.db.execute(f"UPDATE {full} SET tx_count_14d = 99 WHERE account_id = 'A1' AND as_of_date = '2026-05-07'")
    failed = [r.table for r in checks.cut_off(run_sql, PRACTICE, f2_build, f1_build, "2026-05-07") if not r.passed]
    assert failed == ["gold.signal_account_daily"]


def test_the_f1_cut_off_places_know_their_day_and_read_the_rebuilt_activity(world):
    cut = f1_checks.cut_places(world[1], PRACTICE, world[2], "2026-05-07")
    assert cut.through == "2026-05-07" and cut.table("account_activity") == "gold_cut_activity"


def test_the_f2_past_day_proof_writes_only_to_its_own_scratch_table(fresh):
    _, run_sql, f1_build, f2_build, _ = fresh
    count = lambda table: run_sql(f"SELECT count(*) AS n FROM {PRACTICE.table(table)}")[0]["n"]
    before = count("proof_activity")
    checks.cut_off(run_sql, PRACTICE, f2_build, f1_build, "2026-05-07")
    assert count("proof_activity") == before and count(schema.SCRATCH_NAME) > 0


# ── an interrupted, damaged or half-written build (stage 6C-4 step S1) ──
# Everything here works on the made-up practice world in temporary folders.
TABLES = [t.name for t in schema.tables()]
WITH_CATALOG = [*TABLES, schema.CATALOG_NAME]


class Interrupted(RuntimeError):
    """Stands for the program being stopped."""


@pytest.fixture(scope="module")
def f1_only(tmp_path_factory):
    """The practice world with F1 built, the migrations applied and no F2 build, saved: (folder, F1 build)."""
    spark, verdict = practised(tmp_path_factory.mktemp("f2_f1_only"))
    migrate(spark, runner(spark))
    folder = tmp_path_factory.mktemp("f2_f1_saved")
    local.save(spark, folder)
    return folder, verdict["build"]["build"]


@pytest.fixture
def unbuilt(f1_only, tmp_path):
    """Output: (session, runner, F1 build) on a private copy that has no F2 tables yet."""
    spark = GoldSpark(tmp_path)
    local.restore(spark, f1_only[0])
    return spark, runner(spark), f1_only[1]


def run_build(unbuilt) -> dict:
    """Output: what one F2 build call did."""
    spark, run_sql, f1_build = unbuilt
    return build.build(spark, run_sql, PRACTICE, f1_build, "F2_S1", NOW)


def statuses(run_sql, number: int) -> list[str]:
    """Output: the log lines of one build number."""
    found = run_sql(
        f"SELECT `status` FROM {PRACTICE.table(schema.LOG_NAME)} WHERE `build` = {number}"
    )
    order = ["STARTED", "SUCCEEDED", "ROLLED_BACK"]
    return sorted((r["status"] for r in found), key=order.index)


def stored(run_sql, table: str, number: int) -> list[dict]:
    """Output: one build's rows of a table."""
    return run_sql(f"SELECT * FROM {PRACTICE.table(table)} WHERE `_gold_build` = {number}")


def same_as_a_clean_build(run_sql, number: int, world) -> list[str]:
    """Output: the tables of a build that differ from those of a build that was never interrupted.
    """
    return [
        n
        for n in WITH_CATALOG
        if content_hash(stored(run_sql, n, number)) != content_hash(rows(world, n))
    ]


def stop_during(patch, table: str, after_batches: int) -> None:
    """Writes one row a time and stops the program when `table` has had that many batches."""
    real, seen = build.bronze_tables.append, []

    def append(spark, run_sql, full, columns, batch):
        if full == PRACTICE.table(table):
            if len(seen) == after_batches:
                raise Interrupted(table)
            seen.append(len(batch))
        real(spark, run_sql, full, columns, batch)

    patch.setattr(build, "BATCH", 1)
    patch.setattr(build.bronze_tables, "append", append)


def stop_before_success(patch) -> None:
    """Stops the program when every table is written and the build is about to be marked as
    succeeded.
    """
    real = build._log

    def log(*args):
        if args[6] == "SUCCEEDED":
            raise Interrupted("before SUCCEEDED")
        real(*args)

    patch.setattr(build, "_log", log)


def empty(patch, table: str) -> None:
    """Makes one table rightly hold no row."""
    real = build.compute_each

    def compute_each(*args, **kwargs):
        for name, found in real(*args, **kwargs):
            yield name, [] if name == table else found

    patch.setattr(build, "compute_each", compute_each)


def interrupted(unbuilt, monkeypatch, stop, *details) -> None:
    """Runs a build that is stopped part way."""
    with monkeypatch.context() as patch:
        stop(patch, *details)
        with pytest.raises(Interrupted):
            run_build(unbuilt)


@pytest.mark.parametrize("table", ["flow_link", "signal_account_daily"])
def test_a_build_stopped_between_batches_is_never_marked_succeeded(
    unbuilt, world, monkeypatch, table
):
    _, run_sql, f1_build = unbuilt
    interrupted(unbuilt, monkeypatch, stop_during, table, 1)
    assert statuses(run_sql, 1) == ["STARTED"] and len(stored(run_sql, table, 1)) == 1
    again = run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]  # abandoned: it never succeeds
    assert (again["build"], again["abandoned_build"]) == (2, 1)
    assert statuses(run_sql, 2) == ["STARTED", "SUCCEEDED"]
    assert len(stored(run_sql, table, 1)) == 1  # nothing was topped up or deleted
    assert same_as_a_clean_build(run_sql, 2, world) == []
    results, examples = checks.run(
        run_sql, PRACTICE, 2, f1_build
    )  # the independent second calculator among them
    assert examples == [] and [r.table + " " + r.rule_id for r in results if not r.passed] == []


def test_a_build_stopped_between_tables_keeps_the_whole_ones_and_fills_the_rest(
    unbuilt, world, monkeypatch
):
    _, run_sql, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_during, "signal_account_daily", 0)
    again = run_build(unbuilt)
    assert (again["build"], again["abandoned_build"]) == (1, None)
    assert again["kept_from_earlier_attempt"] == TABLES[:3] and again["filled"] == TABLES[3:]
    assert (
        statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]
        and same_as_a_clean_build(run_sql, 1, world) == []
    )


def test_a_build_stopped_just_before_success_is_checked_and_not_written_again(
    unbuilt, world, monkeypatch
):
    _, run_sql, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_before_success)
    assert statuses(run_sql, 1) == ["STARTED"]
    held = {n: len(stored(run_sql, n, 1)) for n in WITH_CATALOG}
    again = run_build(unbuilt)
    assert (again["build"], again["abandoned_build"], again["filled"]) == (1, None, [])
    assert again["kept_from_earlier_attempt"] == TABLES and statuses(run_sql, 1) == [
        "STARTED",
        "SUCCEEDED",
    ]
    assert {n: len(stored(run_sql, n, 1)) for n in WITH_CATALOG} == held
    assert same_as_a_clean_build(run_sql, 1, world) == []


@pytest.mark.parametrize(
    "table, damage",
    [
        (
            "signal_account_daily",
            "UPDATE {t} SET tx_count_14d = tx_count_14d + 1 WHERE account_id = 'A1'",
        ),
        (
            "signal_account_daily",
            "UPDATE {t} SET round_amount_share_30d = NULL WHERE round_amount_share_30d IS NOT NULL",
        ),
        ("flow_link", "DELETE FROM {t} WHERE out_transaction_id = 'P02'"),
        ("flow_path", "INSERT INTO {t} SELECT * FROM {t} LIMIT 1"),
        ("flow_path_hop", "UPDATE {t} SET amount_usd = amount_usd + 0.01 WHERE hop_index = 1"),
        (
            schema.CATALOG_NAME,
            "UPDATE {t} SET meaning = 'something else' WHERE column_name = 'account_id'",
        ),
    ],
    ids=["changed", "emptied", "missing-row", "duplicated-row", "one-cent", "catalog"],
)
def test_damaged_rows_of_an_unfinished_build_are_not_reused(
    unbuilt, world, monkeypatch, table, damage
):
    spark, run_sql, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_before_success)
    full = f'"{PRACTICE.table(table)}"'
    assert spark.db.execute(damage.format(t=full)).rowcount > 0
    again = run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]
    assert (again["build"], again["abandoned_build"]) == (2, 1)
    assert (
        statuses(run_sql, 2) == ["STARTED", "SUCCEEDED"]
        and same_as_a_clean_build(run_sql, 2, world) == []
    )


def test_a_table_that_is_rightly_empty_builds_and_resumes(unbuilt, monkeypatch):
    _, run_sql, _ = unbuilt
    empty(monkeypatch, "flow_path_hop")
    interrupted(unbuilt, monkeypatch, stop_before_success)
    again = run_build(unbuilt)
    assert (again["build"], again["abandoned_build"], again["rows"]["flow_path_hop"]) == (
        1,
        None,
        0,
    )
    assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]


def test_rows_in_a_table_that_should_be_empty_are_not_reused(unbuilt, monkeypatch):
    _, run_sql, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_before_success)
    empty(monkeypatch, "flow_path_hop")
    again = run_build(unbuilt)
    assert (again["build"], again["abandoned_build"], again["rows"]["flow_path_hop"]) == (2, 1, 0)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]


def test_rows_that_do_not_read_back_as_written_stop_the_build(unbuilt, monkeypatch):
    spark, run_sql, _ = unbuilt
    real = build.store

    def store(spark_, run_sql_, places, table, found, number, run_id, now):
        written = real(spark_, run_sql_, places, table, found, number, run_id, now)
        if table == "signal_account_daily":
            spark.db.execute(f'UPDATE "{PRACTICE.table(table)}" SET tx_count_3d = tx_count_3d + 1')
        return written

    monkeypatch.setattr(build, "store", store)
    with pytest.raises(build.StoredContentError, match="signal_account_daily"):
        run_build(unbuilt)
    assert (
        statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"] and statuses(run_sql, 2) == []
    )  # no automatic second attempt


def test_the_content_digest_depends_on_every_value_and_duplicate_but_not_on_order_or_form():
    kinds = {
        "name": "STRING",
        "amount": "DECIMAL(18,2)",
        "n": "INT",
        "share": "DOUBLE",
        "flag": "BOOLEAN",
        "day": "DATE",
        "at": "TIMESTAMP",
    }
    columns = list(kinds.items())
    row = {
        "name": "a",
        "amount": "12.50",
        "n": 3,
        "share": 0.1,
        "flag": True,
        "day": "2026-05-07",
        "at": "2026-05-07 09:00:00",
    }
    read_back = {
        "name": "a",
        "amount": 12.5,
        "n": "3",
        "share": 0.1,
        "flag": "true",
        "day": date(2026, 5, 7),
        "at": datetime(2026, 5, 7, 9, tzinfo=UTC),
    }
    other = {**row, "name": "b"}
    digest = lambda found: build.content_digest(found, columns)
    assert digest([row]) == digest([read_back])
    assert digest([row, other]) == digest([other, row])
    assert (
        digest([row])[1] == 1
        and digest([row, row])[1] == 2
        and digest([row, row])[0] != digest([row])[0]
    )
    changes = [
        ("name", "b"),
        ("name", ""),
        ("name", None),
        ("amount", "12.51"),
        ("amount", None),
        ("n", 4),
        ("share", 0.1000000000000001),
        ("flag", False),
        ("flag", None),
        ("day", "2026-05-08"),
        ("at", "2026-05-07 09:00:01"),
        ("at", "2026-05-07 09:00:00.5"),
    ]
    for name, value in changes:
        assert digest([{**row, name: value}]) != digest([row]), (name, value)
    assert digest([{**row, "name": None}]) != digest([{**row, "name": ""}])
    assert digest([{**row, "share": -0.0}]) == digest([{**row, "share": 0.0}])


# ── timestamps: one instant, one form ──
def digest_of_a_time(value) -> tuple[str, int]:
    """Output: the digest of a table of one row holding one timestamp."""
    return build.content_digest([{"at": value}], [("at", "TIMESTAMP")])


MINUS_SIX = timezone(timedelta(hours=-6))


@pytest.mark.parametrize(
    "expected, written",
    [
        (
            "2026-05-07 09:00:00.5",
            ["2026-05-07 09:00:00.5", "2026-05-07 09:00:00.500", "2026-05-07 09:00:00.500000"],
        ),
        (
            "2026-05-07 09:00:00",
            ["2026-05-07 09:00:00", "2026-05-07 09:00:00.0", "2026-05-07 09:00:00.000000"],
        ),
        ("2026-05-07 09:00:00", ["2026-05-07 09:00:00", "2026-05-07T09:00:00"]),
        (
            "2026-05-07 09:00:00",
            [
                "2026-05-07T09:00:00Z",
                "2026-05-07T09:00:00+00:00",
                "2026-05-07 09:00:00+0000",
                "2026-05-07 09:00:00-00:00",
                datetime(2026, 5, 7, 9, tzinfo=UTC),
            ],
        ),
        (
            "2026-05-07 09:00:00",
            [
                "2026-05-07 11:00:00+02:00",
                "2026-05-07 03:00:00-06:00",
                "2026-05-07T14:30:00+05:30",
                datetime(2026, 5, 7, 3, tzinfo=MINUS_SIX),
            ],
        ),
        ("2026-05-07 23:30:00", ["2026-05-07 23:30:00Z", "2026-05-08 01:30:00+02:00"]),
        ("2025-12-31 23:00:00", ["2025-12-31 23:00:00Z", "2026-01-01 05:00:00+06:00"]),
        ("2026-05-07 09:00:00.25", ["2026-05-07 09:00:00.25Z", "2026-05-07 11:00:00.250000+02:00"]),
        ("2026-05-07 09:00:00.1234567", ["2026-05-07T09:00:00.12345670Z"]),
    ],
    ids=[
        "half",
        "whole",
        "separator",
        "utc",
        "offsets",
        "midnight",
        "year",
        "both",
        "seven-digits",
    ],
)
def test_one_instant_has_one_form_however_it_is_written(expected, written):
    assert [build._canonical(v, "TIMESTAMP") for v in written] == [expected] * len(written)
    assert {digest_of_a_time(v) for v in written} == {digest_of_a_time(expected)}


@pytest.mark.parametrize(
    "one, other",
    [
        ("2026-05-07 09:00:00.5", "2026-05-07 09:00:00.05"),
        ("2026-05-07 09:00:00.000001", "2026-05-07 09:00:00.000002"),
        ("2026-05-07 09:00:00.1234567", "2026-05-07 09:00:00.1234568"),
        ("2026-05-07 09:00:00", "2026-05-07 09:00:00.0000001"),
        ("2026-05-07 09:00:00+00:00", "2026-05-07 09:00:00+02:00"),
        ("2026-05-07 09:00:00Z", "2026-05-07 09:00:00-00:01"),
        ("2026-05-07 09:00:00", "2026-05-08 09:00:00"),
    ],
)
def test_different_instants_stay_different(one, other):
    assert digest_of_a_time(one) != digest_of_a_time(other)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "yesterday",
        "2026-05-07",
        "2026-05-07 09:00",
        "2026-13-07 09:00:00",
        "2026-05-07 25:00:00",
        "2026-05-07 09:00:60",
        "2026-05-07 09:00:00.",
        "2026-05-07 09:00:00+2",
        "2026-05-07 09:00:00+02",
        "2026-05-07 09:00:00+05:99",
        "2026-05-07 09:00:00+24:00",
        "2026-05-07 09:00:00 CST",
        "0001-01-01 00:00:00+01:00",
        date(2026, 5, 7),
    ],
)
def test_a_time_that_cannot_be_read_safely_fails_the_comparison(value):
    with pytest.raises(build.UnreadableValue):
        digest_of_a_time(value)  # even against itself it is never taken as equal


def test_a_missing_time_is_still_only_missing():
    assert (
        digest_of_a_time(None) == digest_of_a_time(None) != digest_of_a_time("2026-05-07 09:00:00")
    )


def test_stored_times_written_another_way_are_accepted(unbuilt, monkeypatch):
    spark, run_sql, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_before_success)
    full = f'"{PRACTICE.table("flow_path_hop")}"'
    another = "replace(event_ts, ' ', 'T') || '.000000+00:00'"
    assert spark.db.execute(f"UPDATE {full} SET event_ts = {another}").rowcount > 0
    again = run_build(unbuilt)
    assert (again["build"], again["abandoned_build"]) == (1, None)
    assert statuses(run_sql, 1) == ["STARTED", "SUCCEEDED"]


@pytest.mark.parametrize("change", ["event_ts || '.5'", "'yesterday'"], ids=["later", "unreadable"])
def test_stored_times_that_differ_or_cannot_be_read_are_not_reused(
    unbuilt, world, monkeypatch, change
):
    spark, run_sql, _ = unbuilt
    interrupted(unbuilt, monkeypatch, stop_before_success)
    full = f'"{PRACTICE.table("flow_path_hop")}"'
    assert spark.db.execute(f"UPDATE {full} SET event_ts = {change}").rowcount > 0
    again = run_build(unbuilt)
    assert (again["build"], again["abandoned_build"]) == (2, 1)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"]
    assert same_as_a_clean_build(run_sql, 2, world) == []


def test_a_time_that_reads_back_unreadable_stops_the_build(unbuilt, monkeypatch):
    spark, run_sql, _ = unbuilt
    real = build.store

    def store(spark_, run_sql_, places, table, found, number, run_id, now):
        written = real(spark_, run_sql_, places, table, found, number, run_id, now)
        if table == "flow_path_hop":
            spark.db.execute(f"UPDATE \"{PRACTICE.table(table)}\" SET event_ts = 'yesterday'")
        return written

    monkeypatch.setattr(build, "store", store)
    with pytest.raises(build.StoredContentError, match="flow_path_hop"):
        run_build(unbuilt)
    assert statuses(run_sql, 1) == ["STARTED", "ROLLED_BACK"] and statuses(run_sql, 2) == []


# ── the customer signals, worked by hand on invented payments ──
# The day is 31 May 2026. So "the last 7 days" is 25 to 31 May, "the last 30" is 2 to 31 May and "the last 90" is
# 3 March to 31 May.
def signal_world():
    """Output: an invented customer C (and the people around C), as the inputs build.customer_rows reads."""

    def cash(txn, account, day, rec=None):
        return activity_row(txn, account, False, f"{day} 08:00:00", day, "CASH_DEPOSIT", 500.0, rec or day, is_cash=1)

    def move(txn, payer, payee, day, dollars):
        ts = f"{day} 10:00:00"
        return [
            activity_row(txn, payer, True, ts, day, "INTERNAL_TRANSFER", dollars, day, other_account_id=payee),
            activity_row(txn, payee, False, ts, day, "INTERNAL_TRANSFER", dollars, day, other_account_id=payer),
        ]

    def paid_out(txn, account, day, rec, dollars):
        return activity_row(txn, account, True, f"{day} 12:00:00", day, "WIRE", dollars, rec, other_counterparty_id="CP")

    mine = [
        *move("T0", "X1", "X2", "2026-05-10", 400.0),  # before the last 7 days
        paid_out("O0", "X2", "2026-05-11", "2026-05-14", 400.0),  # recorded 3 days late
        *move("T1", "X1", "X2", "2026-05-26", 1000.0),
        paid_out("O1", "X2", "2026-05-27", "2026-05-29", 600.0),  # recorded 2 days late; leaves the customer
        *move("T2", "X1", "X3", "2026-05-28", 500.0),
        *move("R1", "X3", "X1", "2026-05-29", 500.0),  # T2's money comes back to an own account: it has not left
        cash("K1", "X1", "2026-05-29"),  # person P1
        cash("K2", "X1", "2026-05-11", "2026-05-13"),  # P2, recorded 2 days late
        cash("K3", "X3", "2026-04-01"),  # P3, only within 90 days
        cash("K4", "X1", "2026-03-02"),  # P9, one day older than 90 days
        cash("K5", "X1", "2026-05-24", "2026-05-27"),  # P4, one day older than 7 days; 3 days late
        cash("K6", "X1", "2026-05-28"),  # P1 again: one person
        cash("K7", "X1", "2026-05-30", "2026-05-31"),  # nobody named; recorded 1 day after, which is not late
        cash("K8", "X1", "2026-05-30"),  # P5
        cash("K10", "X1", "2026-05-30", "2026-06-02"),  # P8, not yet recorded on 31 May
    ]
    others = [
        cash("K9", "X4", "2026-05-30"),  # P6, on an account C only signs for
        cash("Q1", "Y1", "2026-05-15"),  # D1, person P1
        cash("Q2", "Y1", "2026-05-16"),  # D1 again: one customer
        cash("Q3", "Z1", "2026-05-05"),  # D2, person P2
        cash("Q4", "W1", "2026-05-20"),  # D3, person P3, whom C's accounts did not see in 30 days
        cash("Q5", "W2", "2026-05-01"),  # D4, person P1, one day older than 30 days
        cash("Q6", "W3", "2026-05-20"),  # D5, person P9, whom C's accounts did not see in 30 days
    ]
    token = {
        "K1": "P1", "K2": "P2", "K3": "P3", "K4": "P9", "K5": "P4", "K6": "P1", "K8": "P5", "K9": "P6", "K10": "P8",
        "Q1": "P1", "Q2": "P1", "Q3": "P2", "Q4": "P3", "Q5": "P1", "Q6": "P9",
    }

    def holder(account, customer, role="PRIMARY", since="2024-01-01"):
        return {"account_id": account, "customer_id": customer, "holder_role": role, "valid_from": since, "valid_to": None}

    holders = [
        holder("X1", "C"), holder("X2", "C", "JOINT", "2026-05-10"), holder("X3", "C"),
        holder("X4", "C", "AUTHORIZED_SIGNER", "2026-05-20"), holder("X5", "C", since="2026-05-01"),
        holder("Y1", "D1"), holder("Z1", "D2"), holder("W1", "D3"), holder("W2", "D4"), holder("W3", "D5"),
    ]
    # X2 was opened within 30 days. X5 was opened exactly 30 days before (too long ago); X4 is not C's own.
    opened = {
        a: source.day_number(d)
        for a, d in {
            "X1": "2024-01-01", "X2": "2026-05-10", "X3": "2024-01-01", "X4": "2026-05-20", "X5": "2026-05-01",
        }.items()
    }
    seen = {
        "V1": [("2026-05-28", "C"), ("2026-05-26", "E1"), ("2026-02-20", "E4")],  # E1 in 7 days; E4 older than 90
        "V2": [("2026-05-16", "C"), ("2026-05-11", "E2"), ("2026-04-21", "E7")],  # E2 in 30 days; E7 only in 90
        "V3": [("2026-04-11", "C"), ("2026-03-12", "E3")],  # both only within 90 days
        "V4": [("2026-05-30", "E5")],  # a device C never used
        "V5": [("2026-04-01", "C"), ("2026-05-29", "E8")],  # C used it more than 30 days ago
    }
    sessions = {d: [(source.day_number(day), who) for day, who in found] for d, found in seen.items()}
    silver = source.Silver(opened, {}, {}, {}, {}, token, sessions, {"C": {"V1", "V2", "V3", "V5"}})
    activity = Activity([*mine, *others])
    return SimpleNamespace(
        activity=activity, silver=silver, ownership=source.Ownership(holders), links=flows.build_links(activity)
    )


def signals_of_c(day: str) -> dict:
    """Output: the signal_customer_daily row of customer C for one day of the invented world."""
    inputs = signal_world()
    inputs.customer_days = [("C", source.day_number(day))]
    found = build.customer_rows(inputs, None)
    assert len(found) == 1
    return found[0]


def test_the_thirteen_customer_signals_are_the_hand_worked_ones():
    assert signals_of_c("2026-05-31") == {
        "customer_id": "C", "as_of_date": "2026-05-31", "feature_set_version": "F2",
        "own_accounts_active_7d": 3,  # X1, X2, X3; X4 is not C's own
        "new_accounts_30d": 1,  # X2
        # moved between own accounts in 7 days: T1 1,000 + T2 500 + R1 500 = 2,000; of it only O1's 600 left
        "cross_account_forward_share_7d": 0.3,
        "cash_conductors_all_accounts_7d": 2,  # P1, P5
        "cash_conductors_all_accounts_30d": 4,  # P1, P2, P4, P5
        "cash_conductors_all_accounts_90d": 5,  # P1, P2, P3, P4, P5
        "shared_conductor_customers_30d": 2,  # D1 (P1) and D2 (P2)
        "shared_device_customers_7d": 1,  # E1
        "shared_device_customers_30d": 2,  # E1, E2
        "shared_device_customers_90d": 5,  # E1, E2, E3, E7, E8
        # payment sides of the last 30 days: X1 has 10, X2 has 4, X3 has 2; late: K2, K5, O0, O1
        "late_recorded_share_30d": 4 / 16,
        "complete_30d": True, "complete_90d": True,  # the first payment in the data is on 2 March
    }


def test_an_early_day_has_empty_customer_signals_and_windows_that_say_they_are_incomplete():
    # On 10 March only K4 (2 March) exists for C: no transfers, nothing shared, nobody in the last 7 days.
    assert signals_of_c("2026-03-10") == {
        "customer_id": "C", "as_of_date": "2026-03-10", "feature_set_version": "F2",
        "own_accounts_active_7d": 0, "new_accounts_30d": 0, "cross_account_forward_share_7d": None,
        "cash_conductors_all_accounts_7d": None, "cash_conductors_all_accounts_30d": 1,
        "cash_conductors_all_accounts_90d": 1, "shared_conductor_customers_30d": 0,  # D5's deposit comes later
        "shared_device_customers_7d": 0, "shared_device_customers_30d": 0, "shared_device_customers_90d": 0,
        "late_recorded_share_30d": 0.0, "complete_30d": False, "complete_90d": False,
    }
    middle = signals_of_c("2026-04-15")  # 45 days after the first payment
    assert (middle["complete_30d"], middle["complete_90d"]) == (True, False)


# ── peer values, worked by hand on invented payments (D-167) ──
# A customer is compared with everyone else in the category, never with themselves, and only when there are 20 or more.
LONG_AND_NEW = {**{f"P{n}": n for n in range(1, 22)}, "N1": 3, "N2": 5}


def peers_on_31_may(counts: dict[str, int] = LONG_AND_NEW):
    """Output: (baseline rows by (customer, metric), peer rows by (group, metric)) of an invented month end. `counts`:
    person -> payments of 100 dollars in the last 30 days. Names starting with N became customers this month; the others
    over a year ago. By default: P1 to P21 with 1 to 21 payments, and two new people N1 (3) and N2 (5).
    """
    day, on = source.day_number("2026-05-31"), "2026-05-20"
    rows_ = [
        activity_row(f"{c}_{k}", f"A_{c}", True, f"{on} 09:{k:02d}:00", on, "WIRE", 100.0, on, other_counterparty_id="CP")
        for c, count in counts.items()
        for k in range(count)
    ]
    holders = [
        {"account_id": f"A_{c}", "customer_id": c, "holder_role": "PRIMARY", "valid_from": "2024-01-01", "valid_to": None}
        for c in counts
    ]
    onboarded = {c: source.day_number("2026-05-01" if c.startswith("N") else "2024-01-01") for c in counts}
    silver = source.Silver({}, dict.fromkeys(counts, "INDIVIDUAL"), onboarded, {}, {}, {}, {}, {})
    inputs = SimpleNamespace(
        activity=Activity(rows_), silver=silver, ownership=source.Ownership(holders),
        customer_days=[(c, day) for c in counts],
    )
    metrics, peers = build.baseline_rows(inputs, None, {day})
    return (
        {(r["customer_id"], r["metric_code"]): r for r in metrics},
        {(r["peer_group_id"], r["metric_code"]): r for r in peers},
    )


def figures(row: dict) -> tuple:
    """Output: the peer figures a baseline row carries: (group, how many others, their middle, their spread)."""
    return row["peer_group_id"], row["peer_count"], row["peer_median"], row["peer_mad"]


def test_the_middle_spread_and_score_of_a_peer_group_are_the_hand_worked_ones():
    metrics, peers = peers_on_31_may()
    group = "INDIVIDUAL|TENURE_OVER_365"
    # The group's own row describes all 21: payment counts 1 to 21, middle 11, distances 0, 1, 1, ... 10, 10, middle 5.
    # Money out is 100 times the count; there is no money in.
    for metric, middle, mad in (("TX_COUNT", 11.0, 5.0), ("OUT_USD", 1100.0, 500.0), ("IN_USD", 0.0, 0.0)):
        row = peers[(group, metric)]
        assert (row["members"], row["peer_median"], row["peer_mad"]) == (21, middle, mad), metric
    # Each person is compared with the other 20. P21 against 1..20: middle 10.5; distances 0.5 to 9.5 twice each, middle 5.
    # P1 against 2..21: middle 11.5, spread 5. P11 against 1..10 and 12..21: middle 11; distances 1 to 10 twice, middle 5.5.
    top, bottom, middle = (metrics[(who, "TX_COUNT")] for who in ("P21", "P1", "P11"))
    assert figures(top) == (group, 20, 10.5, 5.0) and figures(bottom) == (group, 20, 11.5, 5.0)
    assert figures(middle) == (group, 20, 11.0, 5.5)
    assert top["peer_z"] == pytest.approx(10.5 / (1.4826 * 5))
    assert bottom["peer_z"] == pytest.approx(-10.5 / (1.4826 * 5))
    assert middle["peer_z"] == 0.0
    money = metrics[("P21", "OUT_USD")]
    assert figures(money) == (group, 20, 1050.0, 500.0) and money["peer_z"] == pytest.approx(1050 / (1.4826 * 500))
    none_in = metrics[("P21", "IN_USD")]  # no spread and the value is the middle: nothing to say
    assert figures(none_in) == (group, 20, 0.0, 0.0) and none_in["peer_z"] is None


def test_a_widened_peer_group_holds_at_least_twenty_members():
    # N1 and N2 are two new people, too few on their own, so each is widened to all individuals: all 23, including the 21
    # who have a narrower group of their own. Each is compared with the other 22.
    metrics, peers = peers_on_31_may()
    group = metrics[("N1", "TX_COUNT")]["peer_group_id"]
    assert group == "INDIVIDUAL"
    found = peers[(group, "TX_COUNT")]
    assert found["members"] >= 20, (found["members"], found["peer_median"], found["peer_mad"])
    # 1..21 plus 3 and 5: the middle of the 23 is 10, the spread 5.
    assert (found["members"], found["peer_median"], found["peer_mad"]) == (23, 10.0, 5.0)
    # without N1's 3 (1..21 and 5), or without N2's 5 (1..21 and 3): middle 10.5, spread 5.5
    for who, value in (("N1", 3), ("N2", 5)):
        row = metrics[(who, "TX_COUNT")]
        assert figures(row) == (group, 22, 10.5, 5.5), who
        assert row["peer_z"] == pytest.approx((value - 10.5) / (1.4826 * 5.5)), who
    # each person is in one group only
    assert metrics[("P21", "TX_COUNT")]["peer_group_id"] == "INDIVIDUAL|TENURE_OVER_365"
    assert len(metrics) == 6 * 23


def test_nineteen_others_are_too_few_even_in_the_widest_category():
    # Twenty people: each has only 19 others, narrow or wide. No comparison is made, and none reads as "normal".
    metrics, peers = peers_on_31_may({f"P{n}": n for n in range(1, 21)})
    row = metrics[("P20", "TX_COUNT")]
    assert figures(row) == ("INDIVIDUAL", 19, None, None) and row["peer_z"] is None
    described = peers[("INDIVIDUAL", "TX_COUNT")]  # the category is still described: 1..20, middle 10.5, spread 5
    assert (described["members"], described["peer_median"], described["peer_mad"]) == (20, 10.5, 5.0)
    metrics, _ = peers_on_31_may({"P1": 4})
    assert figures(metrics[("P1", "TX_COUNT")]) == ("INDIVIDUAL", 0, None, None)


def test_twenty_others_are_enough_and_nineteen_are_not():
    groups = baselines.assign_peers({f"C{n}": ["narrow", "wide"] for n in range(20)} | {"D": ["wide"]})
    assert groups["C0"] == "wide"  # 20 in the narrow category: 19 others
    groups = baselines.assign_peers({f"C{n}": ["narrow", "wide"] for n in range(21)} | {"D": ["wide"]})
    assert groups["C0"] == "narrow" and groups["D"] == "wide"  # 21: 20 others


def test_only_one_of_several_equal_values_is_left_out():
    assert baselines.median_without([1.0, 5.0, 5.0, 9.0], 5.0) == 5.0  # 1, 5, 9
    assert baselines.median_without([1.0, 2.0, 3.0, 4.0], 1.0) == 3.0
    assert baselines.median_without([1.0, 2.0, 3.0, 4.0], 4.0) == 2.0
    assert baselines.median_without([1.0, 2.0, 3.0, 4.0, 5.0], 3.0) == 3.0  # 1, 2, 4, 5


def test_the_fast_peer_figures_equal_the_simple_independent_ones_on_many_invented_groups():
    draw = random.Random(20261212)  # fixed, so that a failure can be run again
    for size in range(21, 90):
        names = [f"c{n}" for n in range(size)]
        for spread_of in ((0.0, 0.0, 0.0, 1.0, 2.0), tuple(float(n) for n in range(6)), None):
            values = {
                c: draw.choice(spread_of) if spread_of else draw.randrange(-5000, 500000) / 100 for c in names
            }
            described, found = baselines.compare_peers({c: ["G"] for c in names}, values)
            assert described["G"][0] == size
            for c in names:
                count, middle, mad = reference.compared_with_others(c, names, values)
                got = found[c]
                assert (got["peer_count"], got["peer_median"], got["peer_mad"]) == (count, middle, mad), (size, c)
                assert got["peer_z"] == reference.Second.z(values[c], middle, mad), (size, c)


def test_the_peer_figures_are_left_out_with_the_volume_signals():
    assert set(schema.VOLUME_COLUMNS["baseline_metric_daily"]) >= {"peer_count", "peer_median", "peer_mad", "peer_z"}
    assert set(schema.VOLUME_COLUMNS["baseline_peer_daily"]) == {"peer_median", "peer_mad"}


# ── filled-in peer figures through storage, the second calculator and the past-day proof ──
def with_many_people(real):
    """Output: the practice rows with 22 more people, P01 to P22, who made 1 to 22 payments of 100 dollars on 20 May.
    The practice world alone has three customers, too few for any peer comparison.
    """
    found = real()
    for n in range(1, 23):
        customer, account = f"P{n:02d}", f"PA{n:02d}"
        found["customer"].append(practice._customer(customer))
        found["account"].append(practice._account(account))
        found["account_holder"].append(practice._holder(account, customer))
        found["payment_transaction"] += [
            practice._pay(f"W{n:02d}_{k:02d}", "2026-05-20", f"09:{k:02d}:00", "WIRE", "100.00",
                          originator_account_id=account, beneficiary_counterparty_id="CP1", beneficiary_country_code="XX")
            for k in range(n)
        ]
    return found


@pytest.fixture(scope="module")
def many(tmp_path_factory):
    """The larger invented world with F1 and F2 built, saved: (folder, F1 build, F2 build)."""
    real = practice.rows
    practice.rows = lambda: with_many_people(real)
    try:
        spark = GoldSpark(tmp_path_factory.mktemp("f2_many"))
        run_sql = runner(spark)
        f1_tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        f1_build = load.build(spark, run_sql, PRACTICE, "GLD_MANY", NOW)["build"]
    finally:
        practice.rows = real
    migrate(spark, run_sql)
    f2_build = build.build(spark, run_sql, PRACTICE, f1_build, "F2_MANY", NOW)["build"]
    folder = tmp_path_factory.mktemp("f2_many_saved")
    local.save(spark, folder)
    return folder, f1_build, f2_build


@pytest.fixture
def peopled(many, tmp_path):
    """Output: (session, runner, F1 build, F2 build) on a private copy of the larger invented world."""
    spark = GoldSpark(tmp_path)
    local.restore(spark, many[0])
    return spark, runner(spark), many[1], many[2]


MONTH_END = "2026-05-31"
ONE_ROW = f"customer_id = 'P01' AND metric_code = 'TX_COUNT' AND as_of_date = '{MONTH_END}'"


def change(spark, table: str, assignment: str, where: str) -> None:
    """Damages stored values of one F2 table behind the checks' back."""
    spark.db.execute(f'UPDATE "{PRACTICE.table(table)}" SET {assignment} WHERE {where}')


def test_filled_peer_figures_pass_every_check_and_the_past_day_proof(peopled):
    _, run_sql, f1_build, number = peopled
    held = run_sql(
        f"SELECT * FROM {PRACTICE.table('baseline_metric_daily')} WHERE `_gold_build` = {number} "
        f"AND `as_of_date` = '{MONTH_END}'"
    )
    compared = {r["customer_id"] for r in held if r["peer_median"] is not None}
    assert {f"P{n:02d}" for n in range(1, 23)} <= compared  # 22 people and C1, C2: 23 others each
    company = [r for r in held if r["customer_id"] == "CB1"]  # one company: nobody to compare with
    assert [figures(r)[1:] for r in company] == [(0, None, None)] * 6 and {r["peer_z"] for r in company} == {None}
    results, examples = checks.run(run_sql, PRACTICE, number, f1_build)
    assert examples == [] and [r.table + " " + r.rule_id for r in results if not r.passed] == []
    proof = checks.cut_off(run_sql, PRACTICE, number, f1_build, MONTH_END)
    assert proof and all(r.passed and r.rows_checked for r in proof if "baseline" in r.table)
    assert [r.rule_id for r in proof if not r.passed] == []


@pytest.mark.parametrize(
    "table, assignment, where",
    [
        ("baseline_metric_daily", "peer_count = peer_count + 1", ONE_ROW),
        ("baseline_metric_daily", "peer_median = peer_median + 1", ONE_ROW),
        ("baseline_metric_daily", "peer_mad = peer_mad + 1", ONE_ROW),
        ("baseline_metric_daily", "peer_z = peer_z + 1", ONE_ROW),
        ("baseline_peer_daily", "members = members + 1", "metric_code = 'TX_COUNT' AND peer_group_id LIKE 'INDIVIDUAL%'"),
    ],
)
def test_the_second_calculator_catches_a_damaged_peer_figure(peopled, table, assignment, where):
    spark, run_sql, _, number = peopled
    change(spark, table, assignment, where)
    results, _ = checks.second_calculator(run_sql, PRACTICE, number)
    assert any(r.table == f"gold.{table}" and not r.passed for r in results)


@pytest.mark.parametrize(
    "assignment, rule",
    [
        ("peer_count = 5", "peer_count_is_the_category_without_the_customer"),
        ("peer_median = NULL", "peer_figures_only_with_enough_others"),
        ("peer_group_id = NULL", "peer_figures_only_with_enough_others"),
    ],
)
def test_the_ordinary_checks_catch_impossible_peer_figures(peopled, assignment, rule):
    spark, run_sql, f1_build, number = peopled
    change(spark, "baseline_metric_daily", assignment, ONE_ROW)
    failed = {r.rule_id for r in checks.ordinary(run_sql, PRACTICE, number, f1_build) if not r.passed}
    assert rule in failed


# ── results made before M004 ──
def emptied(spark, run_sql, number: int) -> None:
    """An older build in a database migrated afterwards: the columns are there and hold nothing."""
    change(spark, "baseline_metric_daily", "peer_count = NULL, peer_median = NULL, peer_mad = NULL", f"_gold_build = {number}")


def removed(spark, run_sql, number: int) -> None:
    """An older database: M004 is not applied, so the columns are not there at all."""
    migrations.roll_back(spark, run_sql, PRACTICE, MIGRATIONS, "M004", NOW)


@pytest.mark.parametrize("older", [emptied, removed], ids=["columns-empty", "columns-absent"])
def test_a_proof_of_a_build_made_before_m004_says_it_cannot_compare_and_does_not_pass(peopled, older):
    spark, run_sql, f1_build, number = peopled
    older(spark, run_sql, number)
    proof = checks.cut_off(run_sql, PRACTICE, number, f1_build, MONTH_END)
    refused = {r.table: r for r in proof if not r.passed}
    assert set(refused) == {"gold.baseline_metric_daily", "gold.baseline_peer_daily"}
    assert all(r.rule_id == f"{checks.NOT_COMPARABLE}:{MONTH_END}" and r.rows_failed for r in refused.values())
    # everything that can still be compared is compared, and passes
    assert any(r.table == "gold.baseline_metric_daily" and r.passed and r.rows_checked for r in proof)
    assert any(r.table == "gold.signal_account_daily" and r.passed and r.rows_checked for r in proof)
    assert proofmatrix.status_of({MONTH_END: {"failed": f1_checks.failed(proof)}}) == "NOT_COMPARABLE"
    # the build's own checks also answer, instead of failing on a column that is not there
    results, _ = checks.run(run_sql, PRACTICE, number, f1_build)
    assert checks.NOT_COMPARABLE in {r.rule_id for r in results if not r.passed}


@pytest.mark.parametrize("older", [emptied, removed], ids=["columns-empty", "columns-absent"])
def test_a_wrong_value_in_an_older_build_is_still_caught(peopled, older):
    spark, run_sql, f1_build, number = peopled
    older(spark, run_sql, number)
    change(spark, "baseline_metric_daily", "value_30d = value_30d + 1", ONE_ROW)
    proof = checks.cut_off(run_sql, PRACTICE, number, f1_build, MONTH_END)
    lines = f1_checks.failed(proof)
    assert any(f"same_without_the_future:{MONTH_END}" in line and "baseline_metric_daily" in line for line in lines)
    assert proofmatrix.status_of({MONTH_END: {"failed": lines}}) == "FAILED"


def test_a_run_of_proofs_passes_only_with_nothing_failed():
    assert proofmatrix.status_of({"a": {"failed": []}, "b": {"failed": []}}) == "PASSED"
    old = f"BLOCK gold.baseline_peer_daily {checks.NOT_COMPARABLE}:a: 1 of 1"
    assert proofmatrix.status_of({"a": {"failed": [old]}, "b": {"failed": []}}) == "NOT_COMPARABLE"
    assert proofmatrix.status_of({"a": {"failed": [old, "BLOCK gold.flow_link same: 1 of 2"]}}) == "FAILED"


# ── the flow columns, worked by hand and worked out again (G4a) ──
# The paths of the practice world, by their payments. P01 is a cash deposit, so nobody "paid" it: its end of a path is
# NONE. A1 and A4 belong to C1, A2 to C2, A3 to CB1.
PATH_COLUMNS = ("origin_node_type", "end_node_type", "start_ts", "end_ts", "retained_share", "distinct_customers",
                "distinct_accounts")
HOP_COLUMNS = ("transaction_id", "from_node_id", "to_node_id", "amount_usd", "delay_hours_from_previous", "event_ts",
               "recorded_ts")
HAND_PATHS = {
    # 3,000 of the 8,000 went on: 5/8 stayed
    ("P01", "P02"): ("NONE", "COUNTERPARTY", "2026-05-01 10:00:00", "2026-05-01 20:00:00", 0.625, 1, 1),
    ("P01", "P03"): ("NONE", "ACCOUNT", "2026-05-01 10:00:00", "2026-05-02 09:00:00", 0.875, 2, 2),
    # two accounts, one person
    ("P01", "P09"): ("NONE", "ACCOUNT", "2026-05-01 10:00:00", "2026-05-07 09:00:00", 0.975, 1, 2),
    ("P01", "P03", "P04"): ("NONE", "ACCOUNT", "2026-05-01 10:00:00", "2026-05-04 09:00:00", 0.8875, 2, 2),
    ("R01", "R03"): ("COUNTERPARTY", "COUNTERPARTY", "2026-05-16 09:00:00", "2026-05-20 09:00:00", 0.5, 1, 1),
    ("R01", "R04"): ("COUNTERPARTY", "COUNTERPARTY", "2026-05-16 09:00:00", "2026-05-21 13:00:00", 0.8, 1, 1),
    ("R02", "R05"): ("COUNTERPARTY", "COUNTERPARTY", "2026-05-18 09:00:00", "2026-05-24 09:00:00", round(8 / 15, 9), 1, 1),
}
HAND_HOPS = {  # payment -> the values of HOP_COLUMNS; the delay is counted from the payment before it on the path
    "P01": ("P01", None, "A1", 8000.0, None, "2026-05-01 10:00:00", "2026-05-01 14:00:00"),
    "P02": ("P02", "A1", "CP1", 3000.0, 10.0, "2026-05-01 20:00:00", "2026-05-01 23:00:00"),
    "P03": ("P03", "A1", "A2", 1000.0, 23.0, "2026-05-02 09:00:00", "2026-05-03 02:00:00"),  # recorded a day later
    "P04": ("P04", "A2", "A1", 900.0, 48.0, "2026-05-04 09:00:00", "2026-05-04 23:00:00"),
    "P09": ("P09", "A1", "A4", 200.0, 143.0, "2026-05-07 09:00:00", "2026-05-07 23:00:00"),
    "R01": ("R01", "CP2", "A3", 2000.0, None, "2026-05-16 09:00:00", "2026-05-16 23:00:00"),
    "R02": ("R02", "CP2", "A3", 1500.0, None, "2026-05-18 09:00:00", "2026-05-18 23:00:00"),
    "R03": ("R03", "A3", "CP3", 1000.0, 96.0, "2026-05-20 09:00:00", "2026-05-20 23:00:00"),
    "R04": ("R04", "A3", "CP4", 400.0, 124.0, "2026-05-21 13:00:00", "2026-05-21 23:00:00"),
    "R05": ("R05", "A3", "CP3", 700.0, 144.0, "2026-05-24 09:00:00", "2026-05-24 23:00:00"),
}
HAND_LINKS = {  # (account, payment out) -> (out_party_type, matching_rule)
    ("A1", "P02"): ("COUNTERPARTY", "FIFO_168H"), ("A1", "P03"): ("ACCOUNT", "FIFO_168H"),
    ("A1", "P09"): ("ACCOUNT", "FIFO_168H"), ("A2", "P04"): ("ACCOUNT", "FIFO_168H"),
    ("A3", "R03"): ("COUNTERPARTY", "FIFO_168H"), ("A3", "R04"): ("COUNTERPARTY", "FIFO_168H"),
    ("A3", "R05"): ("COUNTERPARTY", "FIFO_168H"),
}


def plain(column: str, value):
    """Output: a stored or worked-out value in one form, so that a decimal, a number and its text compare as one."""
    if value is None or column not in ("amount_usd", "retained_share", "delay_hours_from_previous"):
        return value
    return round(float(value), 9)


def by_payments(paths: dict, hops: dict) -> tuple[dict, dict]:
    """Input: path id -> flow_path values and (path id, position) -> flow_path_hop values. Output: the same, known by the
    payments on the path instead of its id, holding the columns under test.
    """
    on = defaultdict(dict)
    for (path, place), row in hops.items():
        on[path][place] = row
    payments = {path: tuple(found[i]["transaction_id"] for i in sorted(found)) for path, found in on.items()}
    assert set(payments) == set(paths)
    return (
        {payments[p]: tuple(plain(c, row[c]) for c in PATH_COLUMNS) for p, row in paths.items()},
        {(payments[p], i): tuple(plain(c, row[c]) for c in HOP_COLUMNS) for (p, i), row in hops.items()},
    )


def stored_flow(run_sql, number: int) -> tuple[dict, dict, dict]:
    """Output: the builder's stored (paths, hops, (account, out) -> the two link columns under test)."""
    found = {
        name: run_sql(f"SELECT * FROM {PRACTICE.table(name)} WHERE `_gold_build` = {number}")
        for name in ("flow_path", "flow_path_hop", "flow_link")
    }
    paths, hops = by_payments(
        {r["path_id"]: r for r in found["flow_path"]},
        {(r["path_id"], r["hop_index"]): r for r in found["flow_path_hop"]},
    )
    links = {(r["account_id"], r["out_transaction_id"]): (r["out_party_type"], r["matching_rule"]) for r in found["flow_link"]}
    return paths, hops, links


def second_flow(run_sql) -> tuple[dict, dict, dict]:
    """Output: the same three, worked out by the second calculator from Silver."""
    second = reference.Second(run_sql, PRACTICE)
    paths, hops = by_payments(*second.paths())
    links = {
        (account, out): (row["out_party_type"], row["matching_rule"])
        for account in sorted(second.sides)
        for (_, out, _), row in second.link_values(account).items()
    }
    return paths, hops, links


@pytest.mark.parametrize("who", ["builder", "second calculator"])
def test_the_flow_columns_are_the_hand_worked_ones(world, who):
    paths, hops, links = stored_flow(world[1], world[3]) if who == "builder" else second_flow(world[1])
    assert paths == HAND_PATHS
    assert hops == {(path, i): HAND_HOPS[payment] for path in HAND_PATHS for i, payment in enumerate(path, 1)}
    assert links == HAND_LINKS


def with_cash_taken_out(real):
    """Output: the practice rows with 50 dollars of the 200 that reached A4 taken out as cash the next day."""
    found = real()
    found["payment_transaction"] += [
        practice._pay("X1", "2026-05-08", "09:00:00", "CASH_WITHDRAWAL", "50.00", originator_account_id="A4",
                      location_id="L1", beneficiary_country_code=None)
    ]
    return found


def test_a_path_that_ends_in_cash_names_nobody(tmp_path):
    real = practice.rows
    practice.rows = lambda: with_cash_taken_out(real)
    try:
        spark = GoldSpark(tmp_path)
        run_sql = runner(spark)
        f1_tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        f1_build = load.build(spark, run_sql, PRACTICE, "GLD_CASH", NOW)["build"]
    finally:
        practice.rows = real
    migrate(spark, run_sql)
    number = build.build(spark, run_sql, PRACTICE, f1_build, "F2_CASH", NOW)["build"]
    for paths, hops, links in (stored_flow(run_sql, number), second_flow(run_sql)):
        # 8,000 in, 50 out as cash: nobody was paid
        assert paths[("P01", "P09", "X1")] == (
            "NONE", "NONE", "2026-05-01 10:00:00", "2026-05-08 09:00:00", 0.99375, 1, 2)
        assert hops[(("P01", "P09", "X1"), 3)] == (
            "X1", "A4", None, 50.0, 24.0, "2026-05-08 09:00:00", "2026-05-08 23:00:00")
        assert links[("A4", "X1")] == ("NONE", "FIFO_168H")
    results, examples = checks.second_calculator(run_sql, PRACTICE, number)
    assert examples == [] and all(r.passed and r.rows_checked for r in results)


CYCLE, P02_LINK, P04_HOP = "path_type = 'CYCLE'", "out_transaction_id = 'P02'", "transaction_id = 'P04'"


@pytest.mark.parametrize(
    "table, column, wrong, where",
    [
        ("flow_link", "out_party_type", "'NONE'", P02_LINK),
        ("flow_link", "matching_rule", "'ANOTHER_RULE'", P02_LINK),
        ("flow_path", "origin_node_type", "'ACCOUNT'", CYCLE),
        ("flow_path", "end_node_type", "'COUNTERPARTY'", CYCLE),
        ("flow_path", "start_ts", "'2026-05-01 10:00:01'", CYCLE),
        ("flow_path", "end_ts", "'2026-05-04 09:00:01'", CYCLE),
        ("flow_path", "retained_share", "0.5", CYCLE),
        ("flow_path", "distinct_customers", "3", CYCLE),
        ("flow_path", "distinct_accounts", "3", CYCLE),
        ("flow_path_hop", "transaction_id", "'P09'", P04_HOP),
        ("flow_path_hop", "from_node_id", "'A9'", P04_HOP),
        ("flow_path_hop", "to_node_id", "'A9'", P04_HOP),
        ("flow_path_hop", "amount_usd", "900.01", P04_HOP),
        ("flow_path_hop", "delay_hours_from_previous", "49.0", P04_HOP),
        ("flow_path_hop", "event_ts", "'2026-05-04 09:00:01'", P04_HOP),
        ("flow_path_hop", "recorded_ts", "'2026-05-04 23:00:01'", P04_HOP),
        ("flow_path", "truncated", "1", CYCLE),
    ],
)
def test_the_second_calculator_catches_each_damaged_flow_column(fresh, table, column, wrong, where):
    spark, run_sql = fresh[0], fresh[1]
    spark.db.execute(f'UPDATE "{PRACTICE.table(table)}" SET {column} = {wrong} WHERE {where}')
    results, examples = checks.second_calculator(run_sql, PRACTICE, fresh[3])
    assert any(r.table == f"gold.{table}" and not r.passed for r in results)
    # this column, not merely the row, is what differed
    assert any(e.startswith(f"{table} ") and f" {column}: stored" in e for e in examples), examples


def test_the_second_calculator_takes_no_calculation_from_the_builder():
    tree = ast.parse((SOURCE / "reference.py").read_text(encoding="utf-8"))
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert not [a for node in ast.walk(tree) if isinstance(node, ast.Import) for a in node.names if "aml_platform" in a.name]
    assert not [node.module for node in imports if node.module.startswith("aml_platform.gold.f2.")]
    # from the F2 package only the written-down limits, and the table descriptions
    for node in imports:
        if node.module == "aml_platform.gold.f2":
            assert [a.name for a in node.names if not a.name.isupper() and a.name != "schema"] == []


# ── reversed money (D-168): a payment counts as reversed from the day its reversal was recorded ──
def inn(txn, day, amount=100.0, reversed_on=None):
    """Output: money into account X, as F1's activity holds it."""
    return activity_row(txn, "X", False, f"{day} 09:00:00", day, "WIRE", amount, day, reversed_recorded_date=reversed_on)


def outg(txn, day, amount=100.0, reversed_on=None):
    """Output: money out of account X to an outside party."""
    return activity_row(txn, "X", True, f"{day} 09:00:00", day, "WIRE", amount, day, other_counterparty_id="C",
                        reversed_recorded_date=reversed_on)


D1, D2, D3, D4 = "2026-05-01", "2026-05-02", "2026-05-03", "2026-05-04"


@pytest.mark.parametrize(
    "payments, links",
    [
        # I1 is reversed before the money goes out on 3 May: the next money in pays instead
        ([inn("I1", D1, reversed_on=D2), inn("I2", D2), outg("O1", D3)], [("I2", "O1", 100.0)]),
        ([inn("I1", D1, reversed_on=D3), inn("I2", D2), outg("O1", D3)], [("I2", "O1", 100.0)]),  # the same day
        ([inn("I1", D1, reversed_on=D4), inn("I2", D2), outg("O1", D3)], [("I1", "O1", 100.0)]),  # later: stays
        ([inn("I1", D1), inn("I2", D2), outg("O1", D3)], [("I1", "O1", 100.0)]),
        ([inn("I1", D1, reversed_on=D2), outg("O1", D3)], []),  # nothing else to take
        # the money out is itself reversed: on its own day it forwards nothing, and I1 is free for O2
        ([inn("I1", D1), outg("O1", D3, reversed_on=D3), outg("O2", D4)], [("I1", "O2", 100.0)]),
        ([inn("I1", D1), outg("O1", D3, reversed_on=D4)], [("I1", "O1", 100.0)]),  # later: stays
        # 40 of I1 went on before its reversal; the 60 left of it is not used afterwards
        ([inn("I1", D1, reversed_on=D3), outg("O1", D2, 40.0), inn("I2", D3), outg("O2", D4, 60.0)],
         [("I1", "O1", 40.0), ("I2", "O2", 60.0)]),
    ],
    ids=["before", "same-day", "after", "never", "nothing-else", "out-same-day", "out-later", "partly-used"],
)
def test_money_reversed_by_the_day_it_would_go_on_is_not_linked(payments, links):
    found = flows.links_of_account(Activity(payments).by_account["X"])
    assert [(k.into, k.out, k.cents / 100) for k in found] == links


def test_a_path_holding_money_reversed_by_its_day_is_not_written_nor_extended():
    def link(a, i, o, day):
        return flows.Link(a, day, i, o, 100, 1.0, "ACCOUNT", "Z")

    chain = [link("A", "T1", "T2", 1), link("B", "T2", "T3", 3), link("C", "T3", "T4", 3)]
    written = lambda reversed_on: [[k.out for k in c] for c, _ in flows.enumerate_paths(chain, reversed_on)]
    assert written({"T1": 2}) == [["T2"]]  # known by day 3: only the path written on day 1 stands
    assert written({"T1": 3}) == [["T2"]]  # recorded on the day itself
    assert written({"T1": 4}) == [["T2"], ["T2", "T3"], ["T2", "T3", "T4"]]


def _in(txn, account, day, amount="100.00", time="09:00:00", **more):
    return practice._pay(txn, day, time, "WIRE", amount, originator_counterparty_id="CP1", beneficiary_account_id=account, **more)


def _out(txn, account, day, amount="100.00", **more):
    return practice._pay(txn, day, "09:00:00", "WIRE", amount, originator_account_id=account, beneficiary_counterparty_id="CP3", **more)


def _move(txn, payer, payee, day, amount="100.00"):
    return practice._pay(txn, day, "09:00:00", "INTERNAL_TRANSFER", amount, originator_account_id=payer, beneficiary_account_id=payee)


def _undo(txn, of, account, day, recorded="12:00:00", time="08:00:00", money_back_in=False, **more):
    """Output: the reversal of a payment of an account, recorded on a day at a time."""
    ends = ({"originator_counterparty_id": "CP1", "beneficiary_account_id": account} if money_back_in
            else {"originator_account_id": account, "beneficiary_counterparty_id": "CP1"})
    return practice._pay(txn, day, time, "WIRE", "100.00", posted=f"{day} {recorded}", reversal_of_transaction_id=of, **ends, **more)


def _day(n):
    return f"2026-05-{n:02d}"


# one account for each case of matching (V), and chains of two accounts for the paths (P, S, M)
REVERSAL_ACCOUNTS = ("V1", "V2", "V3", "V4", "V5", "V6", "V7", "P1A", "P1B", "P2A", "P2B", "P3A", "P3B", "P4A", "P4B",
                     "SA", "SB", "MA", "MB")


def with_reversals(real):
    """Output: the practice rows with invented accounts whose money is reversed at chosen moments."""
    found = real()
    found["customer"].append(practice._customer("RV"))
    found["account"] += [practice._account(a) for a in REVERSAL_ACCOUNTS]
    found["account_holder"] += [practice._holder(a, "RV") for a in REVERSAL_ACCOUNTS]
    pays = []
    for v in ("V1", "V2", "V3", "V4", "V5"):  # 100 in, 100 in, then 100 out on the 13th
        pays += [_in(f"{v}I1", v, _day(10), transaction_status="COMPLETED" if v == "V5" else "REVERSED"),
                 _in(f"{v}I2", v, _day(11))]
    pays += [_out("V1O", "V1", _day(13)), _undo("V1R", "V1I1", "V1", _day(12))]
    # the same day, the reversal recorded after the money went out, and before it: the clock does not matter
    pays += [_out("V2O", "V2", _day(13), posted=f"{_day(13)} 10:00:00"), _undo("V2R", "V2I1", "V2", _day(13), "23:30:00")]
    pays += [_out("V3O", "V3", _day(13)), _undo("V3R", "V3I1", "V3", _day(13), "01:00:00", "00:30:00")]
    pays += [_out("V4O", "V4", _day(13)), _undo("V4R", "V4I1", "V4", _day(14))]
    pays += [_out("V5O", "V5", _day(13)), _undo("V5R", "V5I1", "V5", _day(12), transaction_status="REJECTED")]
    pays += [_in("V6I", "V6", _day(10)), _out("V6O1", "V6", _day(12), transaction_status="REVERSED"),
             _undo("V6R", "V6O1", "V6", _day(12), "23:30:00", money_back_in=True), _out("V6O2", "V6", _day(13))]
    pays += [_in("V7I1", "V7", _day(10), transaction_status="REVERSED"), _out("V7O1", "V7", _day(11), "40.00"),
             _undo("V7R", "V7I1", "V7", _day(12)), _in("V7I2", "V7", _day(12)), _out("V7O2", "V7", _day(13), "60.00")]
    # money in, on to a second account on the 11th, out again on the 13th; the first money reversed at different times
    for name, undone in (("P1", 12), ("P2", None), ("P3", 13), ("P4", 14)):
        pays += [_in(f"{name}I", f"{name}A", _day(10), transaction_status="REVERSED" if undone else "COMPLETED"),
                 _move(f"{name}O1", f"{name}A", f"{name}B", _day(11)), _out(f"{name}O2", f"{name}B", _day(13))]
        if undone:
            pays.append(_undo(f"{name}R", f"{name}I", f"{name}A", _day(undone)))
    # a split: 60 goes to a second account, 40 elsewhere; the 40 is reversed before the 60 moves on
    pays += [_in("SI", "SA", _day(10)), _move("Sa", "SA", "SB", _day(11), "60.00"),
             _out("Sb", "SA", _day(12), "40.00", transaction_status="REVERSED"),
             _undo("SR", "Sb", "SA", _day(13), money_back_in=True), _out("Sa2", "SB", _day(14), "60.00")]
    # a merge: 40 and 60 in, 100 on; the 40 is reversed before the 100 moves again
    pays += [_in("MI1", "MA", _day(10), "40.00", "08:00:00", transaction_status="REVERSED"),
             _in("MI2", "MA", _day(10), "60.00"), _move("Mo", "MA", "MB", _day(11)),
             _undo("MR", "MI1", "MA", _day(12)), _out("Mo2", "MB", _day(13))]
    found["payment_transaction"] += pays
    return found


@pytest.fixture(scope="module")
def reversed_world(tmp_path_factory):
    """The invented reversals with F1 and F2 built, saved: (folder, F1 build, F2 build)."""
    real = practice.rows
    practice.rows = lambda: with_reversals(real)
    try:
        spark = GoldSpark(tmp_path_factory.mktemp("f2_rev"))
        run_sql = runner(spark)
        f1_tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        f1_build = load.build(spark, run_sql, PRACTICE, "GLD_REV", NOW)["build"]
    finally:
        practice.rows = real
    migrate(spark, run_sql)
    f2_build = build.build(spark, run_sql, PRACTICE, f1_build, "F2_REV", NOW)["build"]
    folder = tmp_path_factory.mktemp("f2_rev_saved")
    local.save(spark, folder)
    return folder, f1_build, f2_build


@pytest.fixture
def undone(reversed_world, tmp_path):
    """Output: (session, runner, F1 build, F2 build) on a private copy of the invented reversals."""
    spark = GoldSpark(tmp_path)
    local.restore(spark, reversed_world[0])
    return spark, runner(spark), reversed_world[1], reversed_world[2]


HAND_REVERSAL_LINKS = {  # account -> (money in, money out, dollars, day of the link)
    "V1": [("V1I2", "V1O", 100.0, _day(13))], "V2": [("V2I2", "V2O", 100.0, _day(13))],
    "V3": [("V3I2", "V3O", 100.0, _day(13))], "V4": [("V4I1", "V4O", 100.0, _day(13))],
    "V5": [("V5I1", "V5O", 100.0, _day(13))], "V6": [("V6I", "V6O2", 100.0, _day(13))],
    "V7": [("V7I1", "V7O1", 40.0, _day(11)), ("V7I2", "V7O2", 60.0, _day(13))],
    # the link that carried money later reversed is history, and stays
    "P1A": [("P1I", "P1O1", 100.0, _day(11))], "P1B": [("P1O1", "P1O2", 100.0, _day(13))],
}
HAND_SHARES = {  # (account, day) -> forwarded_share_7d: of the money in that still stands, what went on
    ("V1", 13): 1.0, ("V2", 13): 1.0, ("V3", 13): 1.0,
    ("V4", 13): 0.5, ("V4", 14): 0.0,  # reversed on the 14th: from then on it is not counted
    ("V5", 13): 0.5,  # a rejected reversal is no reversal
    ("V6", 12): 0.0, ("V6", 13): 1.0, ("V7", 11): 0.4, ("V7", 13): 0.6,
}
HAND_REVERSAL_PATHS = {  # payments -> path type; a path holding a payment reversed by its day is not written
    ("P1I", "P1O1"): "CHAIN",
    ("P2I", "P2O1"): "CHAIN", ("P2I", "P2O1", "P2O2"): "CHAIN",
    ("P3I", "P3O1"): "CHAIN",
    ("P4I", "P4O1"): "CHAIN", ("P4I", "P4O1", "P4O2"): "CHAIN",
    ("SI", "Sa"): "CHAIN", ("SI", "Sb"): "SPLIT", ("SI", "Sa", "Sa2"): "CHAIN",  # the reversed 40 no longer splits
    ("MI1", "Mo"): "MERGE", ("MI2", "Mo"): "MERGE", ("MI2", "Mo", "Mo2"): "CHAIN",  # the reversed 40 no longer merges
}


def path_types(paths: dict, hops: dict) -> dict:
    """Output: payments on a path -> its type, for the invented chains."""
    on = defaultdict(dict)
    for (path, place), row in hops.items():
        on[path][place] = row["transaction_id"]
    found = {tuple(on[p][i] for i in sorted(on[p])): row["path_type"] for p, row in paths.items()}
    ours = {payments[0] for payments in HAND_REVERSAL_PATHS}  # the practice world has paths of its own
    return {payments: kind for payments, kind in found.items() if payments[0] in ours}


def stored_reversal_values(run_sql, number: int) -> tuple[dict, dict]:
    """Output: the builder's stored (account -> links, path types) of the invented accounts."""
    of_build = lambda name: run_sql(f"SELECT * FROM {PRACTICE.table(name)} WHERE `_gold_build` = {number}")
    links = defaultdict(list)
    for r in sorted(of_build("flow_link"), key=lambda r: r["out_transaction_id"]):
        links[r["account_id"]].append(
            (r["in_transaction_id"], r["out_transaction_id"], float(r["matched_amount_usd"]), r["as_of_date"]))
    paths = path_types({r["path_id"]: r for r in of_build("flow_path")},
                       {(r["path_id"], r["hop_index"]): r for r in of_build("flow_path_hop")})
    return {a: links[a] for a in HAND_REVERSAL_LINKS}, paths


def second_reversal_values(run_sql) -> tuple[dict, dict]:
    """Output: the same two, worked out by the second calculator from Silver."""
    second = reference.Second(run_sql, PRACTICE)
    links = {
        account: [(into, out, row["matched_amount_usd"], row["as_of_date"])
                  for (_, out, into), row in sorted(second.link_values(account).items(), key=lambda kv: kv[0][1])]
        for account in HAND_REVERSAL_LINKS
    }
    return links, path_types(*second.paths())


@pytest.mark.parametrize("who", ["builder", "second calculator"])
def test_links_and_paths_leave_out_reversed_money(reversed_world, undone, who):
    links, paths = stored_reversal_values(undone[1], undone[3]) if who == "builder" else second_reversal_values(undone[1])
    assert links == HAND_REVERSAL_LINKS
    assert paths == HAND_REVERSAL_PATHS


def test_the_forwarded_shares_agree_with_the_links_about_reversed_money(undone):
    found = {
        (r["account_id"], int(r["as_of_date"][-2:])): r["forwarded_share_7d"]
        for r in undone[1](f"SELECT * FROM {PRACTICE.table('signal_account_daily')} WHERE `_gold_build` = {undone[3]}")
    }
    assert {key: found[key] for key in HAND_SHARES} == pytest.approx(HAND_SHARES)


def test_reversed_money_passes_every_check_and_the_past_day_proof(undone):
    _, run_sql, f1_build, number = undone
    results, examples = checks.run(run_sql, PRACTICE, number, f1_build)
    assert examples == [] and [r.table + " " + r.rule_id for r in results if not r.passed] == []
    # before, on and after the days money was reversed: a later reversal changes nothing written earlier
    for day in (_day(11), _day(12), _day(13), _day(14)):
        proof = checks.cut_off(run_sql, PRACTICE, number, f1_build, day)
        assert [r.table + " " + r.rule_id for r in proof if not r.passed] == [], day


@pytest.mark.parametrize(
    "table, assignment, where, rule",
    [
        # V4's money in was reversed on the 14th: a link dated that day would be using reversed money
        ("flow_link", "as_of_date = '2026-05-14'", "out_transaction_id = 'V4O'", "no_link_uses_money_reversed_by_its_day"),
        ("flow_path", "as_of_date = '2026-05-12'",
         f"path_id IN (SELECT path_id FROM \"{PRACTICE.table('flow_path_hop')}\" WHERE transaction_id = 'P1O1')",
         "no_path_holds_money_reversed_by_its_day"),
    ],
    ids=["link", "path"],
)
def test_the_ordinary_checks_catch_stored_reversed_money(undone, table, assignment, where, rule):
    spark, run_sql, f1_build, number = undone
    spark.db.execute(f'UPDATE "{PRACTICE.table(table)}" SET {assignment} WHERE {where}')
    failed = {r.rule_id for r in checks.ordinary(run_sql, PRACTICE, number, f1_build) if not r.passed}
    assert rule in failed


# ── split and merge with reversed money (D-168 point 4, confirmed by the owner) ──
# Every case is a small chain of invented accounts. A path's type is judged on the path's own day, the day its last
# payment was recorded, and counts only links whose two payments stand on that day. All days are in May 2026.
def _split(z):
    """60 and 40 go out of A from 100 that came in; B sends the 60 on, on the 14th."""
    return [_in(f"{z}I", f"{z}A", _day(10)), _move(f"{z}a", f"{z}A", f"{z}B", _day(11), "60.00"),
            _out(f"{z}b", f"{z}A", _day(12), "40.00"), _out(f"{z}c", f"{z}B", _day(14), "60.00")]


def _merge(z):
    """40 and 60 come into A, 100 goes on to B on the 11th, and out of B on the 14th."""
    return [_in(f"{z}I", f"{z}A", _day(10), "40.00", "08:00:00"), _in(f"{z}J", f"{z}A", _day(10), "60.00"),
            _move(f"{z}o", f"{z}A", f"{z}B", _day(11)), _out(f"{z}c", f"{z}B", _day(14))]


def _reverse(z, what, day, money_back_in=False, account="A"):
    """The reversal of one payment of a case, recorded on a day."""
    return _undo(f"{z}R{what}", f"{z}{what}", f"{z}{account}", _day(day), money_back_in=money_back_in)


SPLIT_VALID = {("I", "a"): "CHAIN", ("I", "b"): "SPLIT", ("I", "a", "c"): "SPLIT"}
MERGE_VALID = {("I", "o"): "MERGE", ("J", "o"): "MERGE", ("I", "o", "c"): "MERGE", ("J", "o", "c"): "MERGE"}
CASES = {  # case -> (payments, path -> type as worked out by hand)
    # every link stands: the split and the merge are still there on the 14th
    "ZV": (_split("ZV"), SPLIT_VALID),
    "ZW": (_merge("ZW"), MERGE_VALID),
    # the 40 that went the other way is reversed on the 13th: on the 14th the 60 did not split
    "ZS": ([*_split("ZS"), _reverse("ZS", "b", 13, money_back_in=True)],
           {("I", "a"): "CHAIN", ("I", "b"): "SPLIT", ("I", "a", "c"): "CHAIN"}),
    # the 40 is reversed on the day it went out: it was never a branch at all
    "ZT": ([*_split("ZT"), _reverse("ZT", "b", 12, money_back_in=True)], {("I", "a"): "CHAIN", ("I", "a", "c"): "CHAIN"}),
    # the 40 that came in is reversed on the 12th: on the 14th the 60 merges with nothing, and no path holds the 40
    "ZM": ([*_merge("ZM"), _reverse("ZM", "I", 12)],
           {("I", "o"): "MERGE", ("J", "o"): "MERGE", ("J", "o", "c"): "CHAIN"}),
    # both amounts that came in are reversed: nothing of the merge is left to make a longer path
    "ZN": ([*_merge("ZN"), _reverse("ZN", "I", 12), _reverse("ZN", "J", 12)], {("I", "o"): "MERGE", ("J", "o"): "MERGE"}),
    # reversals recorded on the 15th, after every path was written: nothing earlier changes
    "ZL": ([*_split("ZL"), _reverse("ZL", "b", 15, money_back_in=True)], SPLIT_VALID),
    "ZK": ([*_merge("ZK"), _reverse("ZK", "I", 15)], MERGE_VALID),
    # where the rule stops: 100 comes to X and is passed to A as Y; A adds 50 of its own and pays 150 on. The first 100
    # is reversed. Y itself stands, so the link that carries it still counts towards the merge; only a path that holds
    # the reversed payment itself is left out.
    "ZU": ([_in("ZUI", "ZUX", _day(10)), _move("ZUY", "ZUX", "ZUA", _day(11)), _in("ZUJ", "ZUA", _day(11), "50.00"),
            _move("ZUo", "ZUA", "ZUB", _day(12), "150.00"), _undo("ZURI", "ZUI", "ZUX", _day(13)),
            _out("ZUc", "ZUB", _day(14), "150.00")],
           {("I", "Y"): "CHAIN", ("I", "Y", "o"): "MERGE", ("J", "o"): "MERGE", ("J", "o", "c"): "MERGE"}),
}


def with_cases(real):
    """Output: the practice rows with the accounts and payments of every split and merge case."""
    found = real()
    pays = [p for payments, _ in CASES.values() for p in payments]
    accounts = sorted({p[side] for p in pays for side in ("originator_account_id", "beneficiary_account_id") if p.get(side)})
    found["customer"].append(practice._customer("ZZ"))
    found["account"] += [practice._account(a) for a in accounts]
    found["account_holder"] += [practice._holder(a, "ZZ") for a in accounts]
    found["payment_transaction"] += pays
    return found


@pytest.fixture(scope="module")
def shapes(tmp_path_factory):
    """Every split and merge case with F1 and F2 built: (session, runner, F1 build, F2 build)."""
    real = practice.rows
    practice.rows = lambda: with_cases(real)
    try:
        spark = GoldSpark(tmp_path_factory.mktemp("f2_shapes"))
        run_sql = runner(spark)
        f1_tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        f1_build = load.build(spark, run_sql, PRACTICE, "GLD_SHAPE", NOW)["build"]
    finally:
        practice.rows = real
    migrate(spark, run_sql)
    return spark, run_sql, f1_build, build.build(spark, run_sql, PRACTICE, f1_build, "F2_SHAPE", NOW)["build"]


def of_case(paths: dict, hops: dict, case: str) -> dict:
    """Output: the case's paths, payments (without the case's prefix) -> type."""
    on = defaultdict(dict)
    for (path, place), row in hops.items():
        on[path][place] = row["transaction_id"]
    found = {tuple(on[p][i] for i in sorted(on[p])): row["path_type"] for p, row in paths.items()}
    return {tuple(t[2:] for t in pays): kind for pays, kind in found.items() if pays[0].startswith(case)}


@pytest.fixture(scope="module")
def both(shapes):
    """Output: who -> (paths, hops), as the builder stored them and as the second calculator works them out."""
    of_build = lambda name: shapes[1](f"SELECT * FROM {PRACTICE.table(name)} WHERE `_gold_build` = {shapes[3]}")
    return {
        "builder": ({r["path_id"]: r for r in of_build("flow_path")},
                    {(r["path_id"], r["hop_index"]): r for r in of_build("flow_path_hop")}),
        "second calculator": reference.Second(shapes[1], PRACTICE).paths(),
    }


@pytest.mark.parametrize("who", ["builder", "second calculator"])
@pytest.mark.parametrize("case", list(CASES))
def test_a_split_or_merge_counts_only_links_that_stand_on_the_paths_day(both, case, who):
    paths, hops = both[who]
    assert of_case(paths, hops, case) == CASES[case][1]


def test_a_later_reversal_leaves_the_links_and_the_onward_link_of_a_dropped_path(shapes):
    held = {
        (r["in_transaction_id"], r["out_transaction_id"])
        for r in shapes[1](f"SELECT * FROM {PRACTICE.table('flow_link')} WHERE `_gold_build` = {shapes[3]}")
    }
    # links made before their money was reversed are history, reversed on the 12th or the 15th alike
    assert {("ZLI", "ZLb"), ("ZKI", "ZKo"), ("ZMI", "ZMo"), ("ZNI", "ZNo"), ("ZNJ", "ZNo")} <= held
    # B paid on after both amounts were reversed: the money is still linked from B's payment in, though no path holds it
    assert ("ZNo", "ZNc") in held
    assert ("ZTI", "ZTb") not in held  # reversed on its own day: never linked


def test_the_split_and_merge_cases_pass_every_check_and_the_past_day_proof(shapes):
    _, run_sql, f1_build, number = shapes
    results, examples = checks.run(run_sql, PRACTICE, number, f1_build)
    assert examples == [] and [r.table + " " + r.rule_id for r in results if not r.passed] == []
    for day in range(11, 16):  # each day a path was written or a reversal recorded
        proof = checks.cut_off(run_sql, PRACTICE, number, f1_build, _day(day))
        assert [r.table + " " + r.rule_id for r in proof if not r.passed] == [], day


# ── the limit of 50 paths from one starting payment (D-169) ──
# Payment P reaches a hub, which passes it on in payments Bnn, and most receivers pass theirs on again in CBnn. So
# branch nn gives the paths (P, Bnn) and (P, Bnn, CBnn). Days are counted from the start of each case.
BOTH = pytest.mark.parametrize("who", ["builder", "second calculator"])


def hop(into, out, day=1):
    """A link: payment `into` passed on as payment `out`, recorded on a day."""
    return flows.Link(f"account of {into}", day, into, out, 10000, 1.0, "ACCOUNT", "Z")


def branches(numbers, day=1, letter="B", onward=True) -> list:
    """The links of some branches: P to Bnn and, when the receiver passes it on, Bnn to CBnn."""
    found = []
    for n in numbers:
        name = f"{letter}{n:02d}"
        found.append(hop("P", name, day))
        if onward:
            found.append(hop(name, f"C{name}", day))
    return found


def paths_of(numbers, letter="B", onward=True) -> list[tuple]:
    """The paths of those branches, as tuples of payments."""
    names = [f"{letter}{n:02d}" for n in numbers]
    return [("P", n) for n in names] + ([("P", n, f"C{n}") for n in names] if onward else [])


def written_on(day, paths, marked) -> dict:
    """Payments on a path -> (the day it is written, whether it is marked)."""
    return {path: (day, marked) for path in paths}


class SecondFromLinks(reference.Second):
    """The second calculator's own path search, given the links and reversal days instead of reading Silver."""

    def __init__(self, links, reversed_on):
        self.sides = {link.account: () for link in links}
        self._by_account = defaultdict(list)
        for link in links:
            found = {"account": link.account, "day": link.day, "into": link.into, "out": link.out}
            self._by_account[link.account].append(found)
        self._gone = reversed_on

    def links(self, account):
        return self._by_account[account]

    def path_values(self, chain, txns, before, after, cut):
        return {"payments": tuple(txns), "day": chain[-1]["day"], "truncated": cut}

    def hop_values(self, txns):
        return []


def kept_paths(who, links, reversed_on=None) -> dict:
    """Payments on a path -> (its day, whether it is marked), as one of the two calculators finds them."""
    if who == "builder":
        found = flows.enumerate_paths(links, reversed_on)
        return {(c[0].into, *(k.out for k in c)): (c[-1].day, cut) for c, cut in found}
    found, _ = SecondFromLinks(links, reversed_on or {}).paths()
    return {v["payments"]: (v["day"], v["truncated"]) for v in found.values()}


@BOTH
@pytest.mark.parametrize(
    "late",
    [[hop("P", "A01", 5)], [hop("CB01", "Z99", 5)]],  # a branch that sorts first; a payment deeper on the first branch
    ids=["branch-sorting-first", "deeper-payment"],
)
def test_data_of_a_later_day_never_changes_the_paths_of_an_earlier_day(who, late):
    base = branches(range(1, 26))  # 50 paths, all on day 1
    full = written_on(1, paths_of(range(1, 26)), True)
    assert kept_paths(who, base) == full
    assert kept_paths(who, base + late) == full  # nor is the later path written: the places are taken


@BOTH
def test_at_49_50_and_51_paths_on_one_day(who):
    short = branches(range(1, 25)) + branches([25], onward=False)  # 24 branches that pay on, one that does not
    forty_nine = paths_of(range(1, 25)) + paths_of([25], onward=False)
    assert kept_paths(who, short) == written_on(1, forty_nine, False)
    fifty = short + branches([2], letter="A", onward=False)
    assert kept_paths(who, fifty) == written_on(1, forty_nine + paths_of([2], "A", onward=False), True)
    one_more = fifty + branches([1], letter="A", onward=False)
    # the last in line by payment ids gets no place: (P, B25)
    expected = paths_of(range(1, 25)) + paths_of([1, 2], "A", onward=False)
    assert kept_paths(who, one_more) == written_on(1, expected, True)


@BOTH
def test_the_limit_is_for_each_starting_payment_not_for_all_together(who):
    def fan(start):  # 30 payments passed on from one starting payment
        return [hop(start, f"{start}{n:02d}") for n in range(1, 31)]

    every = [(start, f"{start}{n:02d}") for start in ("P", "Q") for n in range(1, 31)]
    assert kept_paths(who, fan("P") + fan("Q")) == written_on(1, every, False)  # 60 paths, neither start at its limit


@BOTH
def test_only_the_paths_of_the_day_the_places_fill_are_marked(who):
    links = branches(range(1, 21)) + branches(range(1, 11), day=5, letter="A")  # 40 paths, then 20 more
    assert kept_paths(who, links) == {
        **written_on(1, paths_of(range(1, 21)), False),  # the later ids sort first, and that changes nothing
        **written_on(5, paths_of(range(1, 6), "A"), True),
    }


WITHOUT_CB03 = [p for p in paths_of(range(1, 26)) if p != ("P", "B03", "CB03")] + [("P", "B26")]


@BOTH
@pytest.mark.parametrize(
    "payment, day, expected",
    [  # 26 branches make 52 paths, so without a reversal B26 gets no place
        ("CB03", None, paths_of(range(1, 26))),
        ("CB03", 0, WITHOUT_CB03),  # reversed before the paths' day
        ("CB03", 1, WITHOUT_CB03),  # on it
        ("CB03", 2, paths_of(range(1, 26))),  # after it: nothing already written changes
        ("B03", 1, paths_of([1, 2, *range(4, 27)])),  # neither the path nor what extends it takes a place
    ],
    ids=["never", "before", "on-the-day", "after", "whole-branch"],
)
def test_a_reversed_path_takes_no_place(who, payment, day, expected):
    reversed_on = {} if day is None else {payment: day}
    assert kept_paths(who, branches(range(1, 27)), reversed_on) == written_on(1, expected, True)


@BOTH
def test_the_order_the_links_are_given_in_changes_nothing(who):
    links = branches(range(1, 21)) + branches(range(1, 16), day=5, letter="A") + [hop("CB01", "Z99", 5)]
    expected = kept_paths(who, links)
    shuffler = random.Random(50)
    for _ in range(5):
        shuffler.shuffle(links)
        assert kept_paths(who, links) == expected


def with_a_busy_start(real):
    """The practice rows with one payment passed on in 25 branches and on again (50 paths), and two days later one
    more branch whose payment id sorts first.
    """
    found = real()
    names = [f"B{n:02d}" for n in range(1, 26)]
    accounts = ["LH", "LRA01", *(f"LR{n}" for n in names)]
    found["customer"].append(practice._customer("LM"))
    found["account"] += [practice._account(a) for a in accounts]
    found["account_holder"] += [practice._holder(a, "LM") for a in accounts]
    pays = [_in("LP", "LH", _day(10), "2700.00")]
    for n in names:
        pays += [_move(f"L{n}", "LH", f"LR{n}", _day(11)), _out(f"LC{n}", f"LR{n}", _day(11))]
    pays.append(_move("LA01", "LH", "LRA01", _day(13)))
    found["payment_transaction"] += pays
    return found


BUSY_PATHS = written_on(
    _day(11),
    [("LP", f"LB{n:02d}") for n in range(1, 26)] + [("LP", f"LB{n:02d}", f"LCB{n:02d}") for n in range(1, 26)],
    True,
)


@pytest.fixture(scope="module")
def busy(tmp_path_factory):
    """The busy start with F1 and F2 built: (runner, F1 build, F2 build)."""
    real = practice.rows
    practice.rows = lambda: with_a_busy_start(real)
    try:
        spark = GoldSpark(tmp_path_factory.mktemp("f2_busy"))
        run_sql = runner(spark)
        f1_tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        f1_build = load.build(spark, run_sql, PRACTICE, "GLD_BUSY", NOW)["build"]
    finally:
        practice.rows = real
    migrate(spark, run_sql)
    return run_sql, f1_build, build.build(spark, run_sql, PRACTICE, f1_build, "F2_BUSY", NOW)["build"]


@BOTH
def test_a_full_build_keeps_a_busy_starts_first_fifty_paths(busy, who):
    run_sql, _, number = busy
    if who == "builder":
        of_build = lambda name: run_sql(f"SELECT * FROM {PRACTICE.table(name)} WHERE `_gold_build` = {number}")
        paths = {r["path_id"]: r for r in of_build("flow_path")}
        hops = {(r["path_id"], r["hop_index"]): r for r in of_build("flow_path_hop")}
    else:
        paths, hops = reference.Second(run_sql, PRACTICE).paths()
    on = defaultdict(dict)
    for (path, place), row in hops.items():
        on[path][place] = row["transaction_id"]
    found = {
        tuple(on[p][i] for i in sorted(on[p])): (row["as_of_date"], source.flag(row["truncated"]))
        for p, row in paths.items()
    }
    assert {payments: v for payments, v in found.items() if payments[0] == "LP"} == BUSY_PATHS


def test_a_busy_start_passes_every_check_and_the_past_day_proof(busy):
    run_sql, f1_build, number = busy
    results, examples = checks.run(run_sql, PRACTICE, number, f1_build)
    assert examples == [] and [r.table + " " + r.rule_id for r in results if not r.passed] == []
    for day in (_day(10), _day(11), _day(13)):
        proof = checks.cut_off(run_sql, PRACTICE, number, f1_build, day)
        assert [r.table + " " + r.rule_id for r in proof if not r.passed] == [], day


# ── the depth of a path, and the report of what lies beyond it (D-170) ──
@BOTH
def test_a_path_holds_no_more_than_four_payments(who):
    chain = [hop(f"T{n}", f"T{n + 1}") for n in range(1, 6)]  # six payments, each paid on in the next
    three = [("T1", "T2"), ("T1", "T2", "T3"), ("T1", "T2", "T3", "T4")]  # no more and no fewer
    assert kept_paths(who, chain) == written_on(1, three, False)


def with_long_chains(real):
    """The practice rows with two chains. D: outside money into DA, on to DB, DC and DD, and two days later back to DA.
    E: the same as far as EC, which pays the fourth payment to an outside party, so nothing goes on from it.
    """
    found = real()
    accounts = ["DA", "DB", "DC", "DD", "EA", "EB", "EC"]
    found["customer"].append(practice._customer("LC"))
    found["account"] += [practice._account(a) for a in accounts]
    found["account_holder"] += [practice._holder(a, "LC") for a in accounts]
    found["payment_transaction"] += [
        _in("DP", "DA", _day(10)), _move("DAB", "DA", "DB", _day(11)), _move("DBC", "DB", "DC", _day(12)),
        _move("DCD", "DC", "DD", _day(13)), _move("DDA", "DD", "DA", _day(15)),
        _in("EP", "EA", _day(10)), _move("EAB", "EA", "EB", _day(11)), _move("EBC", "EB", "EC", _day(12)),
        _out("ECO", "EC", _day(13)),
    ]
    return found


@pytest.fixture(scope="module")
def long_chains(tmp_path_factory):
    """The two chains with F1 and F2 built: (runner, F1 build, F2 build)."""
    real = practice.rows
    practice.rows = lambda: with_long_chains(real)
    try:
        spark = GoldSpark(tmp_path_factory.mktemp("f2_long"))
        run_sql = runner(spark)
        f1_tables.provision(run_sql, PRACTICE, practice.SILVER)
        practice.insert_rows(spark, run_sql, PRACTICE)
        f1_build = load.build(spark, run_sql, PRACTICE, "GLD_LONG", NOW)["build"]
    finally:
        practice.rows = real
    migrate(spark, run_sql)
    return run_sql, f1_build, build.build(spark, run_sql, PRACTICE, f1_build, "F2_LONG", NOW)["build"]


# the one continuation: the loop closes with a fifth payment, back to DA, recorded two days after the path
LOOP = {
    "path_id": reference.name_of_path(["DP", "DAB", "DBC", "DCD"]), "path_date": _day(13),
    "fourth_transaction_id": "DCD", "next_transaction_id": "DDA", "link_date": _day(15),
    "out_party_type": "ACCOUNT", "out_party_id": "DA",
}


def test_the_report_names_the_link_beyond_the_fourth_payment_once_it_is_known(long_chains):
    run_sql, _, number = long_chains
    assert checks.depth_cut_report(run_sql, PRACTICE, number) == [LOOP]  # E's fourth payment goes no further
    assert checks.depth_cut_report(run_sql, PRACTICE, number, as_of=_day(15)) == [LOOP]
    for day in (_day(12), _day(13), _day(14)):  # before the path, on its day and after: not yet known
        assert checks.depth_cut_report(run_sql, PRACTICE, number, as_of=day) == []


def test_the_report_counts_the_build_and_changes_nothing(long_chains):
    run_sql, _, number = long_chains
    asked = []

    def watched(statement):
        asked.append(statement)
        return run_sql(statement)

    assert checks.depth_cut_counts(watched, PRACTICE, number) == {
        "four_payment_paths": 2, "paths_with_a_further_link": 1, "report_rows": 1,
    }
    assert asked and all(s.lstrip().startswith("SELECT") for s in asked)


def test_the_report_takes_a_day_and_nothing_else_as_its_day(long_chains):
    run_sql, _, number = long_chains
    with pytest.raises(ValueError):
        checks.depth_cut_report(run_sql, PRACTICE, number, as_of="2026-05-15' OR '1'='1")


def test_long_chains_pass_every_check_and_the_past_day_proof_and_the_loop_is_not_a_path(long_chains):
    run_sql, f1_build, number = long_chains
    results, examples = checks.run(run_sql, PRACTICE, number, f1_build)
    assert examples == [] and [r.table + " " + r.rule_id for r in results if not r.passed] == []
    for day in (_day(13), _day(15)):
        proof = checks.cut_off(run_sql, PRACTICE, number, f1_build, day)
        assert [r.table + " " + r.rule_id for r in proof if not r.passed] == [], day
    # the limitation itself: money came back to DA, no path says so, and nothing on a path row marks the cut
    paths = run_sql(f"SELECT * FROM {PRACTICE.table('flow_path')} WHERE `_gold_build` = {number}")
    hops = run_sql(f"SELECT * FROM {PRACTICE.table('flow_path_hop')} WHERE `_gold_build` = {number}")
    assert not [h for h in hops if h["transaction_id"] == "DDA"]
    loop = next(p for p in paths if p["path_id"] == LOOP["path_id"])
    assert (loop["hops"], loop["path_type"], source.flag(loop["truncated"])) == (4, "CHAIN", False)
