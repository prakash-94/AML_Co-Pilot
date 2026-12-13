"""Checks of the F2 group 4a tables: the ordinary rules, the traceability and reconciliation rules, the second
calculator and the past-day proof (D-161). All results are blocking.
"""

import hashlib
import time
from collections import defaultdict
from datetime import date
from statistics import median

from aml_platform.gold import Places
from aml_platform.gold import checks as f1
from aml_platform.gold.f2 import MAX_PATH_HOPS, PEER_MIN_MEMBERS, build, reference, schema
from aml_platform.gold.reference import as_day, listed
from aml_platform.quality.checks import Result

SAMPLE, EXTRA = 100, 3
RARE_ACCOUNT = ("max_near_cash_in_any_7d_90d", "cash_gap_cv_90d", "first_time_payee_large_count_30d", "forwarded_share_7d")
CHECKED_MONTH_ENDS = 2  # month ends whose peer groups the second calculator rebuilds
BASELINE_DAYS = 12  # days of each sampled customer whose baselines are recalculated (a fixed scramble, plus month ends)
PEER_COLUMNS = ("peer_group_id", "peer_z", "peer_count", "peer_median", "peer_mad")
# The rule of a result that could not be compared, as opposed to one that differs (D-167).
NOT_COMPARABLE = "not_comparable_made_before_M004"


def of(places: Places, table: str, b: int) -> str:
    """Output: the view of one build's rows of an F2 table."""
    return f"SELECT * FROM {places.table(table)} WHERE `_gold_build` = {int(b)}"


def count(run_sql, query: str) -> int:
    """Output: the number a one-column count query gives."""
    return int(run_sql(query)[0]["n"])


def has_peer_figures(run_sql, places: Places, b: int) -> bool:
    """Output: False for a build made before M004: the table has no peer columns, or the build's rows name a peer group
    and hold no count anywhere. Every row made since that names a group also holds its count.

    Known limitation (D-167): a newer build whose counts were all lost looks the same, so it is reported as made before
    M004 although it is damaged. It is still never a pass: the peer figures are reported as not comparable.
    """
    table = places.table("baseline_metric_daily")
    one = run_sql(f"SELECT * FROM {table} WHERE `_gold_build` = {int(b)} LIMIT 1")
    if not one:
        return True
    if "peer_count" not in one[0]:
        return False
    found = run_sql(f"SELECT count(`peer_group_id`) AS g, count(`peer_count`) AS n FROM {table} WHERE `_gold_build` = {int(b)}")[0]
    return not (int(found["g"]) and not int(found["n"]))


def not_comparable(table: str, rule: str, rows: int) -> Result:
    """Output: a result that says these rows could not be judged. It never counts as passed."""
    return Result(f"gold.{table}", rule, max(rows, 1), max(rows, 1))


def peer_rules(run_sql, places: Places, b: int) -> list[Result]:
    """Output: the peer figures' own rules: a customer's count is their category without them, and the figures are there
    only when there are enough others.
    """
    metric, group = of(places, "baseline_metric_daily", b), of(places, "baseline_peer_daily", b)
    if not has_peer_figures(run_sql, places, b):
        return [not_comparable("baseline_metric_daily", NOT_COMPARABLE, count(run_sql, f"SELECT count(*) AS n FROM ({group}) g"))]
    # One grouping of both tables instead of a join: the stand-in has no index to join on.
    uneven = (
        "SELECT count(*) AS n FROM (SELECT `as_of_date`, `metric_code`, `peer_group_id`, sum(`own`) AS o, min(`size`) AS a, "
        "max(`size`) AS z FROM ("
        f"SELECT `as_of_date`, `metric_code`, `peer_group_id`, 1 AS `own`, `members` AS `size` FROM ({group}) g "
        "UNION ALL SELECT `as_of_date`, `metric_code`, `peer_group_id`, 0, coalesce(`peer_count`, -1) + 1 "
        f"FROM ({metric}) m WHERE `peer_group_id` IS NOT NULL) u GROUP BY `as_of_date`, `metric_code`, `peer_group_id`) x "
        "WHERE x.o <> 1 OR x.a <> x.z"
    )
    filled = "(`peer_median` IS NOT NULL OR `peer_mad` IS NOT NULL OR `peer_z` IS NOT NULL)"
    impossible = (
        f"SELECT count(*) AS n FROM ({metric}) m WHERE "
        f"(`peer_group_id` IS NULL AND (`peer_count` IS NOT NULL OR {filled})) "
        "OR (`peer_group_id` IS NOT NULL AND `peer_count` IS NULL) "
        f"OR (`peer_count` < {PEER_MIN_MEMBERS} AND {filled}) "
        f"OR (`peer_count` >= {PEER_MIN_MEMBERS} AND (`peer_median` IS NULL OR `peer_mad` IS NULL))"
    )
    groups = count(run_sql, f"SELECT count(*) AS n FROM ({group}) g")
    wrong = count(run_sql, uneven)
    rows = count(run_sql, f"SELECT count(*) AS n FROM ({metric}) m")
    return [
        Result("gold.baseline_peer_daily", "peer_count_is_the_category_without_the_customer", max(groups, wrong), wrong),
        Result("gold.baseline_metric_daily", "peer_figures_only_with_enough_others", rows, count(run_sql, impossible)),
    ]


def reversal_rules(run_sql, places: Places, b: int, f1_build: int) -> list[Result]:
    """Output: no stored link uses, and no stored path holds, a payment whose reversal was recorded by the row's own day
    (D-168). Every row is judged, where the second calculator samples accounts.
    """
    activity = f"SELECT * FROM {places.table('account_activity')} WHERE `_gold_build` = {int(f1_build)}"
    gone = f"SELECT * FROM ({activity}) a WHERE `reversed_recorded_date` IS NOT NULL"
    link, path, hops = (of(places, name, b) for name in ("flow_link", "flow_path", "flow_path_hop"))
    # One grouping of both instead of a join: the stand-in has no index to join on.
    links = (
        "SELECT count(*) AS n FROM (SELECT `account_id`, `t`, max(`day`) AS d, min(`gone`) AS r FROM ("
        f"SELECT `account_id`, `in_transaction_id` AS `t`, `as_of_date` AS `day`, NULL AS `gone` FROM ({link}) i "
        f"UNION ALL SELECT `account_id`, `out_transaction_id`, `as_of_date`, NULL FROM ({link}) o "
        f"UNION ALL SELECT `account_id`, `transaction_id`, NULL, `reversed_recorded_date` FROM ({gone}) g"
        ") u GROUP BY `account_id`, `t`) x WHERE x.d >= x.r"
    )
    # Only the hops of reversed payments are joined to their reversal day: they are few.
    paths = (
        "SELECT count(*) AS n FROM (SELECT `path_id`, max(`day`) AS d, min(`gone`) AS r FROM ("
        f"SELECT `path_id`, `as_of_date` AS `day`, NULL AS `gone` FROM ({path}) p "
        "UNION ALL SELECT h.`path_id`, NULL, m.`first` FROM "
        f"(SELECT * FROM ({hops}) s WHERE `transaction_id` IN (SELECT `transaction_id` FROM ({gone}) g1)) h JOIN "
        f"(SELECT `transaction_id`, min(`reversed_recorded_date`) AS `first` FROM ({gone}) g2 GROUP BY `transaction_id`) m "
        "ON m.`transaction_id` = h.`transaction_id`) u GROUP BY `path_id`) x WHERE x.d >= x.r"
    )
    return [
        Result("gold.flow_link", "no_link_uses_money_reversed_by_its_day",
               count(run_sql, f"SELECT count(*) AS n FROM ({link}) l"), count(run_sql, links)),
        Result("gold.flow_path", "no_path_holds_money_reversed_by_its_day",
               count(run_sql, f"SELECT count(*) AS n FROM ({path}) p"), count(run_sql, paths)),
    ]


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
    return results + reversal_rules(run_sql, places, b, f1_build) + peer_rules(run_sql, places, b)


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
    timed("paths and hops", lambda: _paths(run_sql, places, b, world, examples))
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
    if not has_peer_figures(run_sql, places, b):
        return [*out, not_comparable("baseline_peer_daily", NOT_COMPARABLE, 1)]
    ends = sorted({r["as_of_date"] for r in run_sql(f"SELECT DISTINCT `as_of_date` FROM {places.table('baseline_peer_daily')} WHERE `_gold_build` = {int(b)}")})
    pick = [ends[len(ends) // 2], ends[-1]][:CHECKED_MONTH_ENDS] if ends else []
    peers_held, peers_wanted, scored_held, scored_wanted = {}, {}, {}, {}
    for end in pick:
        every = run_sql(f"SELECT * FROM {places.table('baseline_metric_daily')} WHERE `_gold_build` = {int(b)} AND `as_of_date` = '{end}'")
        day = as_day(end)
        group, category = world.peer_groups(day, sorted({r["customer_id"] for r in every}))
        values = {c: {m: v["value_30d"] for m, v in world.baseline_values(c, day).items()} for c in group}
        by_metric = {m: {c: values[c][m] for c in values} for m in schema.METRICS}
        for g, inside in category.items():
            for metric in schema.METRICS:
                found = [by_metric[metric][c] for c in inside]
                middle = median(found)
                peers_wanted[(g, end, metric)] = {"members": len(found), "peer_median": middle, "peer_mad": median(abs(v - middle) for v in found)}
        # Every customer's group and count; the figures, which cost a pass through the category each, for the sampled
        # customers and a few of every group, so that widened groups are always among them.
        figured = set(customers) | {c for g in category for c in sorted(o for o in group if group[o] == g)[:EXTRA]}
        for r in every:
            customer, metric = r["customer_id"], r["metric_code"]
            g = group[customer]
            want = {"peer_group_id": g, "peer_count": len(category[g]) - 1}  # the customer is in it once
            if customer in figured:
                others, middle, mad = reference.compared_with_others(customer, category[g], by_metric[metric])
                value = by_metric[metric][customer]
                want.update(peer_count=others, peer_median=middle, peer_mad=mad, peer_z=world.z(value, middle, mad))
            scored_held[(customer, end, metric)] = r
            scored_wanted[(customer, end, metric)] = want
        for r in run_sql(f"SELECT * FROM {places.table('baseline_peer_daily')} WHERE `_gold_build` = {int(b)} AND `as_of_date` = '{end}'"):
            peers_held[(r["peer_group_id"], end, r["metric_code"])] = r
    out.append(_compare("baseline_peer_daily", "second_calculator", peers_held, peers_wanted, examples))
    out.append(_compare("baseline_metric_daily", "second_calculator_peers", scored_held, scored_wanted, examples))
    return out


def _links(run_sql, places: Places, b: int, world, accounts: list[str], examples: list) -> Result:
    """Output: the result of setting the stored links of the sampled accounts against the simulated ones."""
    rows = run_sql(f"SELECT * FROM {places.table('flow_link')} WHERE `_gold_build` = {int(b)} AND `account_id` IN ({listed(accounts)})")
    held = {(r["account_id"], r["out_transaction_id"], r["in_transaction_id"]): r for r in rows}
    wanted = {key: values for account in accounts for key, values in world.link_values(account).items()}
    return _compare("flow_link", "second_calculator", held, wanted, examples)


def _paths(run_sql, places: Places, b: int, world, examples: list) -> list[Result]:
    """Output: every stored path and every stored hop, set against those found again from the simulated links of all
    accounts.
    """
    paths, hops = world.paths()
    held = {r["path_id"]: r for r in run_sql(of(places, "flow_path", b))}
    held_hops = {(r["path_id"], int(r["hop_index"])): r for r in run_sql(of(places, "flow_path_hop", b))}
    return [
        _compare("flow_path", "second_calculator", held, paths, examples),
        _compare("flow_path_hop", "second_calculator", held_hops, hops, examples),
    ]


def cut_off(run_sql, places: Places, b: int, f1_build: int, day: str) -> list[Result]:
    """Rebuilds one day's F2 rows from F1's activity as it was recorded by that day (Silver cut after it) and compares
    them with the stored rows of that day.
    """
    cut = f1.cut_places(run_sql, places, f1_build, day, schema.SCRATCH_NAME)
    ends = {as_day(r["d"]).toordinal() for r in run_sql(f"SELECT DISTINCT `as_of_date` AS d FROM {places.table('baseline_peer_daily')} WHERE `_gold_build` = {int(b)}")}
    rebuilt = build.compute(build.Inputs(run_sql, cut, f1_build), as_day(day).toordinal(), ends)
    # A build made before M004 compared customers by the earlier rule, so its peer figures cannot be set against
    # today's: everything else is, and the peer figures are reported as not comparable (D-167).
    current = has_peer_figures(run_sql, places, b)
    results = []
    for name, rows in rebuilt.items():
        table = schema.table(name)
        key = [c for c in table.key if c not in ("as_of_date", "feature_set_version")]
        if name == "flow_path_hop":
            ids = {r["path_id"] for r in rebuilt["flow_path"]}
            stored = [r for r in run_sql(of(places, name, b)) if r["path_id"] in ids]
        else:
            stored = run_sql(f"SELECT * FROM {places.table(name)} WHERE `_gold_build` = {int(b)} AND `as_of_date` = '{day}'")
        if not current and name == "baseline_peer_daily":
            if stored:
                results.append(not_comparable(name, f"{NOT_COMPARABLE}:{day}", len(stored)))
            continue
        skipped = set(key) | {"feature_set_version"} | (set() if current else set(PEER_COLUMNS))
        held = {tuple(r[k] for k in key): r for r in stored}
        wanted = {tuple(r[k] for k in key): {c.name: r[c.name] for c in table.columns if c.name not in skipped} for r in rows}
        results.append(_compare(name, f"same_without_the_future:{day}", held, wanted, []))
        if not current and name == "baseline_metric_daily":
            peers = sum(1 for r in stored if r["peer_group_id"] is not None)
            if peers:
                results.append(not_comparable(name, f"{NOT_COMPARABLE}:{day}", peers))
    return results


def depth_cut_report(run_sql, places: Places, b: int, as_of: str | None = None) -> list[dict]:
    """Input: a SQL runner, the places, an F2 build and, if wanted, a day (YYYY-MM-DD). Output: one row for each stored
    link that takes money on from the fourth payment of a stored path of four: a continuation that path does not hold
    (D-170). With a day, only paths dated by it and links dated by it. Only reads; nothing is written or marked. Raises
    ValueError when the day is not a date.

    An indicator, not a completeness check. It looks one payment beyond paths of four payments. It does not follow the
    continuation further, say whether that payment is on another path, or see what was left out by the limit of 50 paths
    or by a reversal. No rows does not show that the path output is complete.
    """
    until = "" if as_of is None else f" AND `as_of_date` <= '{date.fromisoformat(as_of).isoformat()}'"
    paths = f"SELECT `path_id`, `as_of_date` FROM ({of(places, 'flow_path', b)}) p WHERE `hops` = {MAX_PATH_HOPS}{until}"
    fourth = (
        f"SELECT `path_id`, `transaction_id` FROM ({of(places, 'flow_path_hop', b)}) h "
        f"WHERE `hop_index` = {MAX_PATH_HOPS} AND `path_id` IN (SELECT `path_id` FROM ({paths}) q)"
    )
    # only the links out of those fourth payments are joined: they are few, and the stand-in has no index
    links = (
        "SELECT `in_transaction_id`, `out_transaction_id`, `as_of_date`, `out_party_type`, `out_party_id` "
        f"FROM ({of(places, 'flow_link', b)}) l "
        f"WHERE `in_transaction_id` IN (SELECT `transaction_id` FROM ({fourth}) f){until}"
    )
    return run_sql(
        "SELECT p.`path_id`, p.`as_of_date` AS `path_date`, f.`transaction_id` AS `fourth_transaction_id`, "
        "l.`out_transaction_id` AS `next_transaction_id`, l.`as_of_date` AS `link_date`, l.`out_party_type`, "
        f"l.`out_party_id` FROM ({paths}) p JOIN ({fourth}) f ON f.`path_id` = p.`path_id` "
        f"JOIN ({links}) l ON l.`in_transaction_id` = f.`transaction_id` ORDER BY p.`path_id`, l.`out_transaction_id`"
    )


def depth_cut_counts(run_sql, places: Places, b: int) -> dict:
    """Input: a SQL runner, the places and an F2 build. Output: the build's figures from the report above: its paths of
    four payments, how many of them have a further link, and the report's rows. Information, not a check: nothing passes
    or fails on it.
    """
    found = depth_cut_report(run_sql, places, b)
    four = f"SELECT count(*) AS n FROM ({of(places, 'flow_path', b)}) p WHERE `hops` = {MAX_PATH_HOPS}"
    return {
        "four_payment_paths": count(run_sql, four),
        "paths_with_a_further_link": len({r["path_id"] for r in found}),
        "report_rows": len(found),
    }


def run(run_sql, places: Places, b: int, f1_build: int, size: int = SAMPLE, say=lambda line: None) -> tuple[list[Result], list[str]]:
    """Output: (every ordinary check and the second calculator's results, examples of differences)."""
    began = time.perf_counter()
    first = ordinary(run_sql, places, b, f1_build)
    say(f"f2 ordinary checks in {time.perf_counter() - began:.0f} s")
    second, examples = second_calculator(run_sql, places, b, size, say=say)
    return [*first, *second], examples
