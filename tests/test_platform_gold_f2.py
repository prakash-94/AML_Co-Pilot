"""Gold F2 group 4a (D-161): flow links and paths, rolling and burst signals, behavioural baselines and peer groups.

The values the practice world should give are worked out by hand in the comments, from the payments in
aml_platform/gold/practice.py. The second calculator and the past-day proof are run against it, and each is shown to
fail when a stored value is damaged.
"""

import hashlib
import re
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aml_platform import migrations
from aml_platform.dryrun import content_hash
from aml_platform.gold import FORBIDDEN_COLUMNS, SILVER_READ, f2, local
from aml_platform.gold import checks as f1_checks
from aml_platform.gold import schema as f1_schema
from aml_platform.gold.f2 import baselines, build, checks, flows, schema, signals, source
from aml_platform.gold.f2.source import Activity
from aml_platform.gold.local import GoldSpark
from aml_platform.migrations import MigrationError
from aml_platform.migrations.versions import MIGRATIONS
from tests.test_platform_gold import NOW, PRACTICE, practised, runner

SOURCE = Path(f2.__file__).parent


def migrate(spark, run_sql) -> None:
    """Applies the migrations, as the F2 build requires: M003 makes the F2 tables (stage 6C-4 step S3)."""
    assert migrations.apply_all(spark, run_sql, PRACTICE, MIGRATIONS, NOW) == ["M001", "M002", "M003"]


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
