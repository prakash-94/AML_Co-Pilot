"""The checks on a Gold build, written apart from the code that built it.

BLOCK checks: Gold's activity equals Silver's payment sides, both ways; window totals recalculated a
second way straight from Silver match; customer totals equal their accounts at month ends; every
account day has its rows; keys are unique; required values and design rules hold; tables have
exactly the listed columns (no extra column can appear unnoticed); and the audit chain is intact.
The cut-off proof (cut_off) rebuilds one day from Silver with everything later removed: the values
must be identical, or the build has used the future. The activity rebuilt for it is saved in
proof_activity first, so it is worked out once.
"""

import uuid
from dataclasses import dataclass

from aml_platform.bronze import audit as bronze_audit
from aml_platform.bronze.checks import difference_query
from aml_platform.gold import (
    LINEAGE_NAMES,
    OWNING_ROLES,
    SILVER_READ,
    STREAM,
    Places,
    activity,
    features,
    load,
    schema,
)
from aml_platform.quality.checks import Result
from aml_platform.quality.sql_rules import one_pass_query

ROLES = ", ".join(f"'{r}'" for r in OWNING_ROLES)


def _count(run_sql, query: str) -> int:
    """Output: the one number a query gives, under the name n."""
    return int(run_sql(query)[0]["n"])


def _of_build(places: Places, table: str, build: int) -> str:
    """Output: a query for one build's rows of a Gold table."""
    return f"(SELECT * FROM {places.table(table)} WHERE `_gold_build` = {int(build)})"


def activity_matches_silver(run_sql, places: Places, build: int) -> list[Result]:
    """Output: payment sides missing from or invented in account_activity, and amounts that differ."""
    pay = places.silver_table("payment_transaction")
    silver = " UNION ALL ".join(
        f"SELECT `transaction_id`, `{side}_account_id` AS `account_id`, '{way}' AS `direction`, `amount_usd` "
        f"FROM {pay} WHERE `{side}_account_id` IS NOT NULL"
        for side, way in (("originator", "OUT"), ("beneficiary", "IN"))
    )
    columns = ["transaction_id", "account_id", "direction", "amount_usd"]
    listed = ", ".join(f"`{c}`" for c in columns)
    gold = f"SELECT {listed} FROM {_of_build(places, 'account_activity', build)} g"
    found = run_sql(difference_query(silver, gold, columns))[0]
    rows = _count(run_sql, f"SELECT count(*) AS n FROM ({silver}) x")
    wrong = max(int(found["missing"]), int(found["extra"]))
    return [Result("gold.account_activity", "equals_silver_payment_sides", rows, min(wrong, rows))]


def recalculated_totals(run_sql, places: Places, build: int) -> list[Result]:
    """Output: account window rows whose 30-day totals differ when worked out again from Silver.

    It reads Silver payments directly, finds reversals its own way and does not use account_activity.
    """
    pay = places.silver_table("payment_transaction")
    # Spark refuses a sub-query inside a join condition that looks at both sides, so each payment is
    # given the day it was first undone before it is joined to the days.
    payments = (
        f"(SELECT o.*, u.`undone` FROM {pay} o LEFT JOIN (SELECT `reversal_of_transaction_id` AS `of`, "
        f"min(to_date(`posted_ts`)) AS `undone` FROM {pay} WHERE `reversal_of_transaction_id` IS NOT NULL "
        "AND `transaction_status` <> 'REJECTED' GROUP BY `reversal_of_transaction_id`) u "
        "ON u.`of` = o.`transaction_id` WHERE o.`transaction_status` <> 'REJECTED' "
        "AND o.`reversal_of_transaction_id` IS NULL AND o.`posted_ts` IS NOT NULL)"
    )
    usable = (
        "to_date(p.`posted_ts`) <= w.`as_of_date` "
        "AND p.`event_date` > date_add(w.`as_of_date`, -30) AND p.`event_date` <= w.`as_of_date` "
        "AND (p.`undone` IS NULL OR p.`undone` > w.`as_of_date`)"
    )
    table = _of_build(places, "account_window", build)
    results = []
    for column, mine, measure in (
        ("in_usd_30d", "beneficiary", "sum(p.`amount_usd`)"),
        ("out_usd_30d", "originator", "sum(p.`amount_usd`)"),
    ):
        again = (
            f"SELECT w.`account_id`, w.`as_of_date`, coalesce({measure}, 0) AS `again` FROM {table} w "
            f"LEFT JOIN {payments} p ON p.`{mine}_account_id` = w.`account_id` AND {usable} "
            "GROUP BY w.`account_id`, w.`as_of_date`"
        )
        wrong = _count(
            run_sql,
            f"SELECT count(*) AS n FROM {table} t LEFT JOIN ({again}) a ON a.`account_id` = t.`account_id` "
            f"AND a.`as_of_date` = t.`as_of_date` WHERE a.`account_id` IS NULL "
            f"OR abs(CAST(t.`{column}` AS DOUBLE) - CAST(a.`again` AS DOUBLE)) > 0.005",
        )
        rows = _count(run_sql, f"SELECT count(*) AS n FROM {table} t")
        results.append(Result("gold.account_window", f"recalculated:{column}", rows, wrong))
    return results


def customers_equal_accounts(run_sql, places: Places, build: int) -> list[Result]:
    """Output: at month ends, customer totals that differ from the sum over the customer's accounts."""
    holders = places.silver_table("account_holder")
    accounts = _of_build(places, "account_window", build)
    customers = _of_build(places, "customer_window", build)
    month_ends = (
        "(SELECT DISTINCT least(last_day(`recorded_date`), (SELECT max(`recorded_date`) FROM "
        f"{_of_build(places, 'account_activity', build)} z)) AS `day` FROM "
        f"{_of_build(places, 'account_activity', build)} y WHERE `recorded_date` IS NOT NULL)"
    )
    owned = (
        f"SELECT DISTINCT h.`customer_id`, m.`day`, h.`account_id` FROM {holders} h CROSS JOIN {month_ends} m "
        f"WHERE h.`holder_role` IN ({ROLES}) AND h.`valid_from` <= m.`day` "
        "AND (h.`valid_to` IS NULL OR h.`valid_to` > m.`day`)"
    )
    results = []
    for column in ("in_usd_30d", "out_usd_30d", "tx_count_30d"):
        summed = (
            f"SELECT o.`customer_id`, o.`day`, sum(a.`{column}`) AS `total` FROM ({owned}) o "
            f"JOIN {accounts} a ON a.`account_id` = o.`account_id` AND a.`as_of_date` = o.`day` "
            "GROUP BY o.`customer_id`, o.`day`"
        )
        wrong = _count(
            run_sql,
            f"SELECT count(*) AS n FROM ({summed}) s LEFT JOIN {customers} c ON c.`customer_id` = s.`customer_id` "
            "AND c.`as_of_date` = s.`day` WHERE c.`customer_id` IS NULL "
            f"OR abs(CAST(c.`{column}` AS DOUBLE) - CAST(s.`total` AS DOUBLE)) > 0.005",
        )
        rows = _count(run_sql, f"SELECT count(*) AS n FROM ({summed}) s")
        results.append(Result("gold.customer_window", f"equals_accounts:{column}", rows, wrong))
    return results


def rows_complete(run_sql, places: Places, build: int) -> list[Result]:
    """Output: account days with recorded activity that have no row, and feature tables out of step."""
    activity = _of_build(places, "account_activity", build)
    window = _of_build(places, "account_window", build)
    missing = _count(
        run_sql,
        f"SELECT count(*) AS n FROM (SELECT DISTINCT `account_id`, `recorded_date` AS `day` FROM {activity} a "
        "WHERE `recorded_date` IS NOT NULL AND `transaction_status` <> 'REJECTED') d "
        f"LEFT JOIN {window} w ON w.`account_id` = d.`account_id` AND w.`as_of_date` = d.`day` "
        "WHERE w.`account_id` IS NULL",
    )
    rows = _count(run_sql, f"SELECT count(*) AS n FROM {window} w")
    results = [Result("gold.account_window", "every_active_day_has_a_row", max(rows, missing), missing)]
    for subject in ("account", "customer"):
        wanted = _count(run_sql, f"SELECT count(*) AS n FROM {_of_build(places, f'{subject}_window', build)} w")
        for kind in ("features_daily", "behaviour_daily"):
            name = f"{subject}_{kind}"
            held = _count(run_sql, f"SELECT count(*) AS n FROM {_of_build(places, name, build)} t")
            results.append(Result(f"gold.{name}", "one_row_per_subject_day", max(wanted, held), abs(wanted - held)))
    return results


def table_rules(run_sql, places: Places, build: int, table: schema.Table) -> list[Result]:
    """Output: for one table, repeated keys, empty required values, broken CHECK rules and its columns."""
    rows = _of_build(places, table.name, build)
    conditions = [(f"required:{c.name}", f"`{c.name}` IS NULL") for c in table.columns if not c.nullable]
    conditions += [(f"check:{n}", f"NOT ({rule})") for n, rule in enumerate(table.checks, 1)]
    query, ids = one_pass_query(f"{rows} t", conditions)
    found = run_sql(query)[0]
    name = f"gold.{table.name}"
    results = [Result(name, rule, int(found["rows_checked"]), int(found[f"r{n}"])) for n, rule in enumerate(ids)]
    key = ", ".join(f"`{k}`" for k in table.key)
    repeated = _count(
        run_sql,
        f"SELECT coalesce(sum(n - 1), 0) AS n FROM (SELECT count(*) AS n FROM {rows} t GROUP BY {key} "
        "HAVING count(*) > 1) AS repeated",
    )
    results.append(Result(name, "key_unique", int(found["rows_checked"]), repeated))
    wanted = [c.name for c in table.columns] + list(LINEAGE_NAMES)
    described = []
    for row in run_sql(f"DESCRIBE TABLE {places.table(table.name)}"):
        if not row.get("col_name") or str(row["col_name"]).startswith("#"):
            break
        described.append(row["col_name"])
    differing = len(set(wanted) ^ set(described))
    results.append(Result(name, "only_the_listed_columns", max(len(wanted), len(described)), differing))
    return results


@dataclass(frozen=True)
class CutPlaces(Places):
    """The same places, but Silver is cut off after one day and Gold activity is rebuilt from it."""

    def silver_table(self, name: str) -> str:
        """Output: the view of a Silver table with everything after the day removed."""
        Places.silver_table(self, name)  # still refuses a table not on the list
        return f"gold_cut_{name}"

    def table(self, name: str) -> str:
        """Output: Gold activity rebuilt from the cut Silver; other Gold tables as they are."""
        return "gold_cut_activity" if name == "account_activity" else Places.table(self, name)


# For each Silver table, what is removed when everything after a day is removed.
CUTS = {
    "payment_transaction": "(`posted_ts` IS NOT NULL AND to_date(`posted_ts`) <= '{day}') OR (`posted_ts` IS NULL AND `event_date` <= '{day}')",
    "digital_session": "`session_date` <= '{day}'",
    "account": "`opened_date` <= '{day}'",
    "account_holder": "`valid_from` <= '{day}'",
    "customer": "`onboarding_date` <= '{day}'",
    "kyc_profile": "`valid_from` <= '{day}'",
    "business_ownership": "`valid_from` <= '{day}'",
    "crypto_event": "`event_date` <= '{day}'",
}


def cut_off(run_sql, places: Places, build: int, day: str) -> list[Result]:
    """Rebuilds one day's account and customer totals from Silver cut off after that day.

    Input: a day as yyyy-mm-dd, taken from the build itself. Output: the rows of each window table
    that differ from the stored ones, for the subjects stored on that day. The only rows written are
    the rebuilt activity, added to proof_activity under a mark of their own.
    """
    for name in SILVER_READ:
        where = f" WHERE {CUTS[name].format(day=day)}" if name in CUTS else ""
        run_sql(f"CREATE OR REPLACE TEMP VIEW gold_cut_{name} AS SELECT * FROM {places.silver_table(name)}{where}")
    cut = CutPlaces(places.catalog, places.silver, places.gold, places.records, places.audit)
    proof, mark = schema.proof_table().name, f"PRF_{uuid.uuid4().hex[:16].upper()}"
    load.fill(run_sql, cut, proof, lambda where, _: activity.views(where), build, mark, bronze_audit.now())
    run_sql(
        f"CREATE OR REPLACE TEMP VIEW gold_cut_activity AS SELECT * FROM {places.table(proof)} "
        f"WHERE `_run_id` = '{mark}'"
    )
    results = []
    for table, make in (("account_window", features.account_window_views), ("customer_window", features.customer_window_views)):
        steps, final = make(cut, build)
        for name, query in steps:
            run_sql(f"CREATE OR REPLACE TEMP VIEW {name} AS {query}")
        columns = [c.name for c in schema.table(table).columns]
        listed = ", ".join(f"`{c}`" for c in columns)
        key = schema.table(table).key[0]
        stored = f"SELECT {listed} FROM {Places.table(places, table)} WHERE `_gold_build` = {int(build)} AND `as_of_date` = '{day}'"
        again = ", ".join(f"r.`{c}`" for c in columns)
        rebuilt = (
            f"SELECT {again} FROM {final} r JOIN (SELECT `{key}` AS `k` FROM {Places.table(places, table)} "
            f"WHERE `_gold_build` = {int(build)} AND `as_of_date` = '{day}') held ON held.`k` = r.`{key}` "
            f"WHERE r.`as_of_date` = '{day}'"
        )
        found = run_sql(difference_query(stored, rebuilt, columns))[0]
        rows = _count(run_sql, f"SELECT count(*) AS n FROM ({stored}) s")
        wrong = max(int(found["missing"]), int(found["extra"]))
        results.append(Result(f"gold.{table}", f"same_without_the_future:{day}", max(rows, wrong), wrong))
    return results


def proof_day(run_sql, places: Places, build: int) -> str:
    """Output: the second month end of the build (or its only one), for the cut-off proof."""
    rows = run_sql(
        f"SELECT DISTINCT `as_of_date` AS d FROM {places.table('account_window')} w WHERE `_gold_build` = {int(build)} "
        f"AND `as_of_date` = last_day(`as_of_date`) ORDER BY d LIMIT 2"
    )
    return str(rows[-1]["d"])[:10]


def run(run_sql, places: Places, build: int) -> list[Result]:
    """Input: a SQL runner, the places and a build. Output: every check's result."""
    results = []
    results += activity_matches_silver(run_sql, places, build)
    results += recalculated_totals(run_sql, places, build)
    results += customers_equal_accounts(run_sql, places, build)
    results += rows_complete(run_sql, places, build)
    for table in schema.tables():
        results += table_rules(run_sql, places, build, table)
    events, broken = bronze_audit.verify(run_sql, places, STREAM)
    results.append(Result(f"{places.audit}.platform_event", "audit_chain_intact", events, broken))
    return results


def failed(results: list[Result]) -> list[str]:
    """Output: one line for every check that did not pass."""
    return [f"{r.severity} {r.table} {r.rule_id}: {r.rows_failed} of {r.rows_checked}" for r in results if not r.passed]

