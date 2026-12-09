"""Checks of the F2 group 4a tables: the ordinary rules, the traceability and reconciliation rules, the second
calculator and the past-day proof (D-161). All results are blocking.
"""

import hashlib
import time
from collections import defaultdict

from aml_platform.gold import Places
from aml_platform.gold import checks as f1
from aml_platform.gold.f2 import baselines, build, reference, schema
from aml_platform.gold.reference import as_day, listed
from aml_platform.quality.checks import Result

SAMPLE, EXTRA = 100, 3
RARE_ACCOUNT = ("max_near_cash_in_any_7d_90d", "cash_gap_cv_90d", "first_time_payee_large_count_30d", "forwarded_share_7d")
CHECKED_MONTH_ENDS = 2  # month ends whose peer groups the second calculator rebuilds
BASELINE_DAYS = 12  # days of each sampled customer whose baselines are recalculated (a fixed scramble, plus month ends)


def of(places: Places, table: str, b: int) -> str:
    """Output: the view of one build's rows of an F2 table."""
    return f"SELECT * FROM {places.table(table)} WHERE `_gold_build` = {int(b)}"


def count(run_sql, query: str) -> int:
    """Output: the number a one-column count query gives."""
    return int(run_sql(query)[0]["n"])


def ordinary(run_sql, places: Places, b: int, f1_build: int) -> list[Result]:
    """Output: the rules every F2 table must meet, and what ties each table to F1 and to Silver."""
    results = []
    for table in schema.tables():
        results += f1.table_rules(run_sql, places, b, table)
    for subject, window in (("account", "account_window"), ("customer", "customer_window")):
        name = f"signal_{subject}_daily"
        wanted = f"SELECT `{subject}_id`, `as_of_date` FROM {places.table(window)} WHERE `_gold_build` = {int(f1_build)}"
        held = f"SELECT `{subject}_id`, `as_of_date` FROM ({of(places, name, b)}) t"
        results.append(f1._differing(run_sql, f"gold.{name}", "one_row_per_f1_subject_day", wanted, held, [f"{subject}_id", "as_of_date"]))
    wanted = (
        f"SELECT w.`customer_id`, w.`as_of_date`, m.`metric_code` FROM {places.table('customer_window')} w "
        f"CROSS JOIN (SELECT DISTINCT `metric_code` FROM ({of(places, 'baseline_metric_daily', b)}) x) m "
        f"WHERE w.`_gold_build` = {int(f1_build)}"
    )
    held = f"SELECT `customer_id`, `as_of_date`, `metric_code` FROM ({of(places, 'baseline_metric_daily', b)}) t"
    results.append(f1._differing(run_sql, "gold.baseline_metric_daily", "every_metric_for_every_f1_customer_day", wanted, held, ["customer_id", "as_of_date", "metric_code"]))
    link, activity = of(places, "flow_link", b), f"SELECT * FROM {places.table('account_activity')} WHERE `_gold_build` = {int(f1_build)}"
    everything = f"SELECT count(*) AS n FROM ({link}) l"
    for end, column, way in (("in", "in_transaction_id", "IN"), ("out", "out_transaction_id", "OUT")):
        # Set operations and one grouping instead of joins: the stand-in has no index to join on and a join would be quadratic.
        beyond = (
            "SELECT count(*) AS n FROM (SELECT `account_id`, `transaction_id`, sum(`matched`) AS m, max(`amount`) AS a FROM ("
            f"SELECT `account_id`, `{column}` AS `transaction_id`, `matched_amount_usd` AS `matched`, 0 AS `amount` FROM ({link}) l "
            f"UNION ALL SELECT `account_id`, `transaction_id`, 0, `amount_usd` FROM ({activity}) a WHERE `direction` = '{way}') u "
            "GROUP BY `account_id`, `transaction_id`) g WHERE g.m > g.a + 0.005"
        )
        results.append(Result("gold.flow_link", f"no_{end}flow_matched_beyond_its_amount", count(run_sql, everything), count(run_sql, beyond)))
        unknown = (
            f"SELECT count(*) AS n FROM (SELECT `account_id`, `{column}` FROM ({link}) l EXCEPT "
            f"SELECT `account_id`, `transaction_id` FROM ({activity}) a WHERE `direction` = '{way}') x"
        )
        results.append(Result("gold.flow_link", f"{end}_payment_is_a_recorded_{way.lower()}_side_of_the_account", count(run_sql, everything), count(run_sql, unknown)))
    hops = of(places, "flow_path_hop", b)
    pay = places.silver_table("payment_transaction")
    missing = f"SELECT count(*) AS n FROM (SELECT `transaction_id` FROM ({hops}) h EXCEPT SELECT `transaction_id` FROM {pay}) x"
    results.append(Result("gold.flow_path_hop", "every_hop_is_a_silver_payment", count(run_sql, f"SELECT count(*) AS n FROM ({hops}) h"), count(run_sql, missing)))
    pairs = (
        "SELECT `path_id`, `idx`, max(`before`) AS `before`, max(`now`) AS `now` FROM ("
        f"SELECT `path_id`, `hop_index` + 1 AS `idx`, `transaction_id` AS `before`, NULL AS `now` FROM ({hops}) h "
        f"UNION ALL SELECT `path_id`, `hop_index`, NULL, `transaction_id` FROM ({hops}) h) u GROUP BY `path_id`, `idx`"
    )
    joined = (
        f"SELECT count(*) AS n FROM (SELECT `before`, `now` FROM ({pairs}) p WHERE `before` IS NOT NULL AND `now` IS NOT NULL EXCEPT "
        f"SELECT `in_transaction_id`, `out_transaction_id` FROM ({link}) l) x"
    )
    steps = f"SELECT count(*) AS n FROM ({pairs}) p WHERE `before` IS NOT NULL AND `now` IS NOT NULL"
    results.append(Result("gold.flow_path_hop", "every_hop_follows_the_one_before_through_a_link", count(run_sql, steps), count(run_sql, joined)))
    paths = of(places, "flow_path", b)
    size = (
        "SELECT count(*) AS n FROM (SELECT `path_id`, max(`stated`) AS s, sum(`seen`) AS c FROM ("
        f"SELECT `path_id`, `hops` AS `stated`, 0 AS `seen` FROM ({paths}) p UNION ALL SELECT `path_id`, 0, 1 FROM ({hops}) h) u "
        "GROUP BY `path_id`) g WHERE g.s <> g.c"
    )
    results.append(Result("gold.flow_path", "hops_equal_the_hop_rows", count(run_sql, f"SELECT count(*) AS n FROM ({paths}) p"), count(run_sql, size)))
    members = (
        f"SELECT count(*) AS n FROM (SELECT `as_of_date`, `metric_code`, sum(`members`) AS m FROM ({of(places, 'baseline_peer_daily', b)}) x "
        "GROUP BY `as_of_date`, `metric_code`) p JOIN (SELECT `as_of_date`, `metric_code`, count(*) AS c FROM "
        f"({of(places, 'baseline_metric_daily', b)}) y WHERE `peer_group_id` IS NOT NULL GROUP BY `as_of_date`, `metric_code`) q "
        "ON q.`as_of_date` = p.`as_of_date` AND q.`metric_code` = p.`metric_code` WHERE p.m <> q.c"
    )
    results.append(Result("gold.baseline_peer_daily", "members_equal_the_customers_scored", count(run_sql, f"SELECT count(*) AS n FROM ({of(places, 'baseline_peer_daily', b)}) x"), count(run_sql, members)))
    return results


def sample_ids(stored: list[dict], key: str, size: int, rare: tuple[str, ...]) -> list[str]:
    """Output: the subjects to recalculate: a fixed scramble of all of them, plus a few that show each rare fact."""
    ids = sorted({r[key] for r in stored}, key=lambda s: hashlib.sha256(s.encode()).hexdigest())
    chosen = ids[:size]
    for column in rare:
        chosen += sorted({r[key] for r in stored if r[column] not in (None, 0, 0.0)})[:EXTRA]
    return sorted(set(chosen))


def _compare(table: str, rule: str, held: dict, wanted: dict, examples: list) -> Result:
    """Input: stored rows and recalculated rows by key. Output: the result; examples of differences are added."""
    wrong = 0
    for key in sorted(set(held) | set(wanted)):
        if key not in held or key not in wanted:
            wrong += 1
            examples.append(f"{table} {key}: {'not stored' if key not in held else 'not expected'}")
            continue
        found = reference.differences(table, held[key], wanted[key])
        if found:
            wrong += 1
            if len(examples) < 10:
                examples.append(found[0])
    return Result(f"gold.{table}", rule, len(set(held) | set(wanted)), wrong)


def second_calculator(run_sql, places: Places, b: int, size: int = SAMPLE, world: reference.Second | None = None, say=lambda line: None) -> tuple[list[Result], list[str]]:
    """Output: (the second calculator's results, examples of differences), for a sample of accounts and customers on all
    their days, the flow links of the sampled accounts, every path, and the peer groups of some month ends.
    """
    began = time.perf_counter()
    world = world or reference.Second(run_sql, places)
    say(f"second calculator: read Silver in {time.perf_counter() - began:.0f} s")
    examples: list[str] = []
    results = []

    def timed(label: str, work):
        """Runs one part, says how long it took and keeps its results."""
        start = time.perf_counter()
        found = work()
        results.extend(found if isinstance(found, list) else [found])
        say(f"second calculator: {label} in {time.perf_counter() - start:.0f} s")

    stored = run_sql(of(places, "signal_account_daily", b))
    chosen = sample_ids(stored, "account_id", size, RARE_ACCOUNT)
    held = {(r["account_id"], r["as_of_date"]): r for r in stored if r["account_id"] in set(chosen)}
    timed(f"{len(held)} account days", lambda: _compare("signal_account_daily", "second_calculator", held, {k: world.account_values(k[0], as_day(k[1])) for k in held}, examples))
    stored = run_sql(of(places, "signal_customer_daily", b))
    chosen_c = sample_ids(stored, "customer_id", size, ())
    held = {(r["customer_id"], r["as_of_date"]): r for r in stored if r["customer_id"] in set(chosen_c)}
    timed(f"{len(held)} customer days", lambda: _compare("signal_customer_daily", "second_calculator", held, {k: world.customer_values(k[0], as_day(k[1])) for k in held}, examples))
    timed("baselines and peers", lambda: baseline_results(run_sql, places, b, world, chosen_c, examples))
    timed("flow links", lambda: _links(run_sql, places, b, world, chosen, examples))
    timed("paths", lambda: _paths(run_sql, places, b, world, examples))
    return results, examples


def baseline_results(run_sql, places: Places, b: int, world, customers: list[str], examples: list) -> list[Result]:
    """Output: the baseline rows of the sampled customers recalculated, and the peer rows of some month ends."""
    rows = run_sql(f"SELECT * FROM {places.table('baseline_metric_daily')} WHERE `_gold_build` = {int(b)} AND `customer_id` IN ({listed(customers)})")
    keep = defaultdict(list)
    for r in rows:
        keep[r["customer_id"]].append(r["as_of_date"])
    chosen_days = {
        (c, d) for c, found in keep.items()
        for d in sorted(set(found), key=lambda x: hashlib.sha256(f"{c}{x}".encode()).hexdigest())[:BASELINE_DAYS]
    }
    held = {(r["customer_id"], r["as_of_date"], r["metric_code"]): r for r in rows if (r["customer_id"], r["as_of_date"]) in chosen_days}
    wanted = {}
    for customer, day in sorted({(k[0], k[1]) for k in held}):
        for metric, values in world.baseline_values(customer, as_day(day)).items():
            wanted[(customer, day, metric)] = {k: v for k, v in values.items()}
    out = [_compare("baseline_metric_daily", "second_calculator", held, wanted, examples)]
    ends = sorted({r["as_of_date"] for r in run_sql(f"SELECT DISTINCT `as_of_date` FROM {places.table('baseline_peer_daily')} WHERE `_gold_build` = {int(b)}")})
    pick = [ends[len(ends) // 2], ends[-1]][:CHECKED_MONTH_ENDS] if ends else []
    peers_held, peers_wanted, scored_held, scored_wanted = {}, {}, {}, {}
    for end in pick:
        every = run_sql(f"SELECT * FROM {places.table('baseline_metric_daily')} WHERE `_gold_build` = {int(b)} AND `as_of_date` = '{end}'")
        day = as_day(end)
        group = world.peer_groups(day, sorted({r["customer_id"] for r in every}))
        values = defaultdict(lambda: defaultdict(list))
        for customer, metrics in ((c, world.baseline_values(c, day)) for c in group):
            for metric, v in metrics.items():
                values[(group[customer], metric)]["v"].append(v["value_30d"])
        stats = {}
        for (g, metric), found in values.items():
            stats[(g, metric)] = baselines.spread(found["v"])
            peers_wanted[(g, end, metric)] = {"members": len(found["v"]), "peer_median": stats[(g, metric)][0], "peer_mad": stats[(g, metric)][1]}
        for r in every:
            g = group[r["customer_id"]]
            mid, mad = stats[(g, r["metric_code"])]
            scored_held[(r["customer_id"], end, r["metric_code"])] = r
            scored_wanted[(r["customer_id"], end, r["metric_code"])] = {"peer_group_id": g, "peer_z": world.z(r["value_30d"], mid, mad)}
        for r in run_sql(f"SELECT * FROM {places.table('baseline_peer_daily')} WHERE `_gold_build` = {int(b)} AND `as_of_date` = '{end}'"):
            peers_held[(r["peer_group_id"], end, r["metric_code"])] = r
    out.append(_compare("baseline_peer_daily", "second_calculator", peers_held, peers_wanted, examples))
    out.append(_compare("baseline_metric_daily", "second_calculator_peers", scored_held, scored_wanted, examples))
    return out


def _links(run_sql, places: Places, b: int, world, accounts: list[str], examples: list) -> Result:
    """Output: the result of setting the stored links of the sampled accounts against the simulated ones."""
    rows = run_sql(f"SELECT * FROM {places.table('flow_link')} WHERE `_gold_build` = {int(b)} AND `account_id` IN ({listed(accounts)})")
    held = {(r["account_id"], r["out_transaction_id"], r["in_transaction_id"]): r for r in rows}
    wanted = {}
    for account in accounts:
        for k in world.links(account):
            wanted[(account, k["out"], k["into"])] = {
                "as_of_date": k["day"].isoformat(), "matched_amount_usd": k["cents"] / 100, "delay_hours": k["hours"],
                "out_party_id": k["party"] if k["party"] is not None else None,
            }
    return _compare("flow_link", "second_calculator", held, wanted, examples)


def _paths(run_sql, places: Places, b: int, world, examples: list) -> Result:
    """Output: every stored path set against the paths found again from the simulated links of all accounts."""
    held = {r["path_id"]: r for r in run_sql(of(places, "flow_path", b))}
    return _compare("flow_path", "second_calculator", held, world.paths(), examples)


def cut_off(run_sql, places: Places, b: int, f1_build: int, day: str) -> list[Result]:
    """Rebuilds one day's F2 rows from F1's activity as it was recorded by that day (Silver cut after it) and compares
    them with the stored rows of that day.
    """
    cut = f1.cut_places(run_sql, places, f1_build, day, schema.SCRATCH_NAME)
    ends = {as_day(r["d"]).toordinal() for r in run_sql(f"SELECT DISTINCT `as_of_date` AS d FROM {places.table('baseline_peer_daily')} WHERE `_gold_build` = {int(b)}")}
    rebuilt = build.compute(build.Inputs(run_sql, cut, f1_build), as_day(day).toordinal(), ends)
    results = []
    for name, rows in rebuilt.items():
        table = schema.table(name)
        key = [c for c in table.key if c not in ("as_of_date", "feature_set_version")]
        if name == "flow_path_hop":
            ids = {r["path_id"] for r in rebuilt["flow_path"]}
            stored = [r for r in run_sql(of(places, name, b)) if r["path_id"] in ids]
        else:
            stored = run_sql(f"SELECT * FROM {places.table(name)} WHERE `_gold_build` = {int(b)} AND `as_of_date` = '{day}'")
        held = {tuple(r[k] for k in key): r for r in stored}
        wanted = {tuple(r[k] for k in key): {c.name: r[c.name] for c in table.columns if c.name not in key and c.name != "feature_set_version"} for r in rows}
        results.append(_compare(name, f"same_without_the_future:{day}", held, wanted, []))
    return results


def run(run_sql, places: Places, b: int, f1_build: int, size: int = SAMPLE, say=lambda line: None) -> tuple[list[Result], list[str]]:
    """Output: (every ordinary check and the second calculator's results, examples of differences)."""
    began = time.perf_counter()
    first = ordinary(run_sql, places, b, f1_build)
    say(f"f2 ordinary checks in {time.perf_counter() - began:.0f} s")
    second, examples = second_calculator(run_sql, places, b, size, say=say)
    return [*first, *second], examples
