"""Gold F2 group 4a (D-161): flow links and paths, rolling and burst signals, behavioural baselines and peer groups.

The values the practice world should give are worked out by hand in the comments, from the payments in
aml_platform/gold/practice.py. The second calculator and the past-day proof are run against it, and each is shown to
fail when a stored value is damaged.
"""

import hashlib
import random
import re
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
