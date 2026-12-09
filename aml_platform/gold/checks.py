"""The checks on a Gold build, written apart from the code that built it.

BLOCK checks: Gold's activity and payment signs equal Silver's payment sides, both ways; window
totals and other parties' money recalculated a second way straight from Silver match; customer totals
equal their accounts at month ends; every account day, and every subject of a profile at each month
end, has its row; past alerts and cases add up to Silver's; keys are unique; required values and
design rules hold; tables have exactly the listed columns (no extra column can appear unnoticed); and
the audit chain is intact. The cut-off proof (cut_off) rebuilds one day from Silver with everything
later removed, and with results not yet known blanked: the values must be identical, or the build has
used the future. The activity rebuilt for it is saved in proof_activity first, so it is worked out
once.
"""

import uuid
from dataclasses import dataclass

from aml_platform.bronze import audit as bronze_audit
from aml_platform.bronze.checks import difference_query
from aml_platform.gold import (
    FORBIDDEN_COLUMNS,
    LINEAGE_NAMES,
    LONGEST_WINDOW,
    OWNING_ROLES,
    SILVER_READ,
    STREAM,
    Places,
    activity,
    load,
    schema,
    tables,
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


def _standing_payments(places: Places) -> str:
    """Output: Silver payments that went through, each with the day it was first undone."""
    pay = places.silver_table("payment_transaction")
    # Spark refuses a sub-query inside a join condition that looks at both sides, so each payment is
    # given the day it was first undone before it is joined to the days.
    return (
        f"(SELECT o.*, u.`undone` FROM {pay} o LEFT JOIN (SELECT `reversal_of_transaction_id` AS `of`, "
        f"min(to_date(`posted_ts`)) AS `undone` FROM {pay} WHERE `reversal_of_transaction_id` IS NOT NULL "
        "AND `transaction_status` <> 'REJECTED' GROUP BY `reversal_of_transaction_id`) u "
        "ON u.`of` = o.`transaction_id` WHERE o.`transaction_status` <> 'REJECTED' "
        "AND o.`reversal_of_transaction_id` IS NULL AND o.`posted_ts` IS NOT NULL)"
    )


MONTHS = "gold_check_months"


def _month_ends(run_sql, places: Places) -> str:
    """Defines the view of the data's month ends, worked out from Silver, the last one cut at its
    end. Output: the view's name.
    """
    pay = places.silver_table("payment_transaction")
    run_sql(
        f"CREATE OR REPLACE TEMP VIEW {MONTHS} AS "
        "SELECT DISTINCT least(last_day(to_date(p.`posted_ts`)), z.`last`) AS `day` "
        f"FROM {pay} p CROSS JOIN (SELECT max(to_date(`posted_ts`)) AS `last` FROM {pay}) z "
        "WHERE p.`posted_ts` IS NOT NULL"
    )
    return MONTHS


def _differing(run_sql, table: str, rule: str, wanted: str, held: str, columns: list[str]) -> Result:
    """Input: a query for the rows that should be there and one for the rows that are. Output: the
    result: rows missing or invented.
    """
    found = run_sql(difference_query(wanted, held, columns))[0]
    rows = _count(run_sql, f"SELECT count(*) AS n FROM ({wanted}) x")
    wrong = max(int(found["missing"]), int(found["extra"]))
    return Result(table, rule, max(rows, wrong), wrong)


def payment_signs_match_silver(run_sql, places: Places, build: int) -> list[Result]:
    """Output: payment sides missing from or invented in transaction_indicator."""
    pay = places.silver_table("payment_transaction")
    wanted = " UNION ALL ".join(
        f"SELECT `transaction_id`, `{side}_account_id` AS `account_id`, '{way}' AS `direction`, `amount_usd` "
        f"FROM {pay} WHERE `{side}_account_id` IS NOT NULL AND `posted_ts` IS NOT NULL "
        "AND `transaction_status` <> 'REJECTED' AND `reversal_of_transaction_id` IS NULL"
        for side, way in (("originator", "OUT"), ("beneficiary", "IN"))
    )
    columns = ["transaction_id", "account_id", "direction", "amount_usd"]
    listed = ", ".join(f"`{c}`" for c in columns)
    held = f"SELECT {listed} FROM {_of_build(places, 'transaction_indicator', build)} g"
    return [_differing(run_sql, "gold.transaction_indicator", "equals_silver_payments", wanted, held, columns)]


# profile table -> (its subject column, the Silver table, the condition that a subject exists on m.day)
PROFILE_SUBJECTS = (
    ("account_profile", "account_id", "account", "s.`opened_date` <= m.`day` AND (s.`closed_date` IS NULL OR s.`closed_date` >= m.`day`)"),
    ("customer_profile", "customer_id", "customer", "s.`onboarding_date` <= m.`day`"),
    ("counterparty_profile", "counterparty_id", "counterparty", "s.`first_seen_date` <= m.`day`"),
    ("business_profile", "business_id", "business", "s.`incorporation_date` <= m.`day`"),
)


def profiles_complete(run_sql, places: Places, build: int) -> list[Result]:
    """Output: month-end rows missing from or invented in each profile, the pattern values and the
    sensitive table.
    """
    results, months = [], _month_ends(run_sql, places)
    for table, key, source, exists in PROFILE_SUBJECTS:
        wanted = (
            f"SELECT s.`{key}`, m.`day` AS `as_of_date` FROM {places.silver_table(source)} s "
            f"JOIN {months} m ON {exists}"
        )
        held = f"SELECT `{key}`, `as_of_date` FROM {_of_build(places, table, build)} g"
        results.append(_differing(run_sql, f"gold.{table}", "every_subject_at_each_month_end", wanted, held, [key, "as_of_date"]))
    columns = ["customer_id", "as_of_date"]
    pairs = (
        (
            "typology_indicator",
            (
                f"SELECT w.`customer_id`, w.`as_of_date` FROM {_of_build(places, 'customer_window', build)} w "
                f"JOIN {months} m ON m.`day` = w.`as_of_date`"
            ),
        ),
        (
            "customer_sensitive_profile",
            f"SELECT `customer_id`, `as_of_date` FROM {_of_build(places, 'customer_profile', build)} w",
        ),
    )
    for table, wanted in pairs:
        held = f"SELECT `customer_id`, `as_of_date` FROM {_of_build(places, table, build)} g"
        results.append(_differing(run_sql, f"gold.{table}", "every_subject_at_each_month_end", wanted, held, columns))
    return results


def party_money_recalculated(run_sql, places: Places, build: int) -> list[Result]:
    """Output: other-party rows whose money received from our accounts differs when worked out again
    straight from Silver.
    """
    table = _of_build(places, "counterparty_profile", build)
    usable = (
        "p.`originator_account_id` IS NOT NULL AND to_date(p.`posted_ts`) <= w.`as_of_date` "
        f"AND p.`event_date` > date_add(w.`as_of_date`, -{LONGEST_WINDOW}) AND p.`event_date` <= w.`as_of_date` "
        "AND (p.`undone` IS NULL OR p.`undone` > w.`as_of_date`)"
    )
    again = (
        "SELECT w.`counterparty_id`, w.`as_of_date`, coalesce(sum(p.`amount_usd`), 0) AS `again` "
        f"FROM {table} w LEFT JOIN {_standing_payments(places)} p "
        f"ON p.`beneficiary_counterparty_id` = w.`counterparty_id` AND {usable} "
        "GROUP BY w.`counterparty_id`, w.`as_of_date`"
    )
    wrong = _count(
        run_sql,
        f"SELECT count(*) AS n FROM {table} t LEFT JOIN ({again}) a ON a.`counterparty_id` = t.`counterparty_id` "
        "AND a.`as_of_date` = t.`as_of_date` WHERE a.`counterparty_id` IS NULL "
        "OR abs(CAST(t.`received_from_us_usd_90d` AS DOUBLE) - CAST(a.`again` AS DOUBLE)) > 0.005",
    )
    rows = _count(run_sql, f"SELECT count(*) AS n FROM {table} t")
    return [Result("gold.counterparty_profile", "recalculated:received_from_us_usd_90d", rows, wrong)]


def history_adds_up(run_sql, places: Places, build: int) -> list[Result]:
    """Output: month ends whose alert or case counts do not add up to Silver's history."""
    results = []
    for table, column, source, started in (
        ("alert_analytics", "raised_to_date", "alert_history", "raised_date"),
        ("investigation_analytics", "opened_to_date", "investigation_case_history", "opened_date"),
    ):
        months = _month_ends(run_sql, places)
        silver = (
            f"SELECT m.`day`, count(*) AS `n` FROM {months} m JOIN {places.silver_table(source)} s "
            f"ON s.`{started}` <= m.`day` GROUP BY m.`day`"
        )
        gold = f"SELECT `as_of_date` AS `day`, sum(`{column}`) AS `n` FROM {_of_build(places, table, build)} g GROUP BY `as_of_date`"
        wrong = _count(
            run_sql,
            f"SELECT count(*) AS n FROM {months} m LEFT JOIN ({silver}) s ON s.`day` = m.`day` "
            f"LEFT JOIN ({gold}) g ON g.`day` = m.`day` WHERE coalesce(s.`n`, 0) <> coalesce(g.`n`, 0)",
        )
        rows = _count(run_sql, f"SELECT count(*) AS n FROM {months} m")
        results.append(Result(f"gold.{table}", "adds_up_to_silver_history", rows, wrong))
    return results


def recalculated_totals(run_sql, places: Places, build: int) -> list[Result]:
    """Output: account window rows whose 30-day totals differ when worked out again from Silver.

    It reads Silver payments directly, finds reversals its own way and does not use account_activity.
    """
    payments = _standing_payments(places)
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
    """The same places, but Silver is cut off after one day and Gold activity is rebuilt from it.

    `through` is that day: a build run at the end of it knows it, even if nothing was recorded on it (C-088).
    """

    through: str = ""

    def silver_table(self, name: str) -> str:
        """Output: the view of a Silver table with everything after the day removed."""
        Places.silver_table(self, name)  # still refuses a table not on the list
        return f"gold_cut_{name}"

    def table(self, name: str) -> str:
        """Output: Gold activity rebuilt from the cut Silver; other Gold tables as they are."""
        return "gold_cut_activity" if name == "account_activity" else Places.table(self, name)


# For each Silver table with a date of its own, which rows existed by a day.
CUTS = {
    "payment_transaction": "(`posted_ts` IS NOT NULL AND to_date(`posted_ts`) <= '{day}') OR (`posted_ts` IS NULL AND `event_date` <= '{day}')",
    "digital_session": "`session_date` <= '{day}'",
    "account": "`opened_date` <= '{day}'",
    "account_holder": "`valid_from` <= '{day}'",
    "customer": "`onboarding_date` <= '{day}'",
    "kyc_profile": "`valid_from` <= '{day}'",
    "business": "`incorporation_date` <= '{day}'",
    "business_ownership": "`valid_from` <= '{day}'",
    "counterparty": "`first_seen_date` <= '{day}'",
    "crypto_event": "`event_date` <= '{day}'",
    "alert_history": "`raised_date` <= '{day}'",
    "investigation_case_history": "`opened_date` <= '{day}'",
    "trade_invoice": "`issue_date` <= '{day}'",
    "shipment": "`ship_date` IS NULL OR `ship_date` <= '{day}'",
    "fx_rate": "`rate_date` <= '{day}'",
}
# Silver tables Gold reads that the past-day proof cannot rebuild by date, and why (D-160). A table not in CUTS must be here.
NOT_CUT = {
    "country": "a list of countries with no dates; the risk rating is today's rating",
    "location": "a list of places with no dates",
    "ip_address": "one row per address with no date of its own; the anonymiser flag is today's",
    "crypto_wallet": "has a first-seen time but its rows are not cut; the service category is today's classification",
    "commodity": "one reference price range with no dates; dated ranges are in commodity_price_history, which Gold does not read yet",
    "alert_history_transaction": "a link with no date of its own; it is dated through its alert and its payment",
    "investigation_case_account": "a link with no date of its own; it is dated through its case",
}
# Columns of cut tables that hold the latest state, not the state on the day, and are read by Gold anyway.
CURRENT_STATE = {
    "counterparty": ("category_code",),
    "shipment": ("shipment_status",),
}
# What was not yet known by a day: table -> (the date from which it is known, the columns blanked).
LATER = {
    "account": ("closed_date", ("closed_date",)),
    "account_holder": ("valid_to", ("valid_to",)),
    "kyc_profile": ("valid_to", ("valid_to",)),
    "business_ownership": ("valid_to", ("valid_to",)),
    "shipment": ("arrival_date", ("arrival_date",)),
    "alert_history": ("closed_date", ("closed_date", "outcome", "case_id")),
    "investigation_case_history": ("closed_date", ("closed_date", "disposition")),
}
# The tables the proof rebuilds: the working totals, then every table of stage 5B.
PROVEN = ("account_window", "customer_window", *(t.name for t in schema.stage_b_tables()))


def cut_view(places: Places, name: str, day: str) -> str:
    """Output: the query for a Silver table as it would have looked at the end of a day. Columns Gold
    may never read are left out.
    """
    gate, blanked = LATER.get(name, (None, ()))
    columns = [c for c, _, _ in tables.practice_silver(name)[0] if c not in FORBIDDEN_COLUMNS]
    listed = ", ".join(
        f"CASE WHEN `{gate}` <= '{day}' THEN `{c}` END AS `{c}`" if c in blanked else f"`{c}`" for c in columns
    )
    where = f" WHERE {CUTS[name].format(day=day)}" if name in CUTS else ""
    return f"SELECT {listed} FROM {places.silver_table(name)}{where}"


def cut_places(run_sql, places: Places, build: int, day: str, scratch: str | None = None) -> CutPlaces:
    """Cuts Silver after a day and rebuilds Gold's activity from it, once. Output: the places that read the cut Silver
    and the rebuilt activity. Used by the F1 proof below and by the F2 proof (D-161), which names its own scratch table
    (same columns as proof_activity) so that the F1 proof table is not written to.
    """
    for name in SILVER_READ:
        run_sql(f"CREATE OR REPLACE TEMP VIEW gold_cut_{name} AS {cut_view(places, name, day)}")
    cut = CutPlaces(places.catalog, places.silver, places.gold, places.records, places.audit, places.sensitive, day)
    proof, mark = scratch or schema.proof_table().name, f"PRF_{uuid.uuid4().hex[:16].upper()}"
    if scratch:
        steps, final = activity.views(cut)
        for name, query in steps:
            run_sql(f"CREATE OR REPLACE TEMP VIEW {name} AS {query}")
        names = [c.name for c in schema.proof_table().columns]
        listed = ", ".join(f"`{n}`" for n in [*names, *LINEAGE_NAMES])
        chosen = ", ".join([*(f"`{n}`" for n in names), str(int(build)), f"'{mark}'", f"try_cast('{bronze_audit.now()}' AS TIMESTAMP)"])
        run_sql(f"INSERT INTO {cut.table(proof)} ({listed}) SELECT {chosen} FROM {final}")
    else:
        load.fill(run_sql, cut, proof, lambda where, _: activity.views(where), build, mark, bronze_audit.now())
    run_sql(
        f"CREATE OR REPLACE TEMP VIEW gold_cut_activity AS SELECT * FROM {places.table(proof)} "
        f"WHERE `_run_id` = '{mark}'"
    )
    return cut


def cut_off(run_sql, places: Places, build: int, day: str) -> list[Result]:
    """Rebuilds one day's rows from Silver as it looked at the end of that day.

    Input: a day as yyyy-mm-dd, taken from the build itself. Output: the rows of each proven table
    that differ from the stored ones, for the subjects stored on that day. The only rows written are
    the rebuilt activity, added to proof_activity under a mark of their own.
    """
    cut = cut_places(run_sql, places, build, day)
    made = dict(load.STEPS)
    results = []
    for table in PROVEN:
        rule = f"same_without_the_future:{day}"
        of_day = f"FROM {Places.table(places, table)} WHERE `_gold_build` = {int(build)} AND `as_of_date` = '{day}'"
        if not _count(run_sql, f"SELECT count(*) AS n {of_day}"):
            # Only stored rows are compared, so rebuilding a table with none would show nothing.
            results.append(Result(f"gold.{table}", rule, 0, 0))
            continue
        steps, final = made[table](cut, build)
        for name, query in steps:
            run_sql(f"CREATE OR REPLACE TEMP VIEW {name} AS {query}")
        columns = [c.name for c in schema.table(table).columns]
        listed = ", ".join(f"`{c}`" for c in columns)
        keys = [k for k in schema.table(table).key if k not in ("as_of_date", "feature_set_version")]
        again = ", ".join(f"r.`{c}`" for c in columns)
        held = ", ".join(f"`{k}`" for k in keys)
        same = " AND ".join(f"held.`{k}` = r.`{k}`" for k in keys)
        rebuilt = (
            f"SELECT {again} FROM {final} r JOIN (SELECT {held} {of_day}) held ON {same} "
            f"WHERE r.`as_of_date` = '{day}'"
        )
        stored = f"SELECT {listed} {of_day}"
        results.append(_differing(run_sql, f"gold.{table}", rule, stored, rebuilt, columns))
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
    results += payment_signs_match_silver(run_sql, places, build)
    results += profiles_complete(run_sql, places, build)
    results += party_money_recalculated(run_sql, places, build)
    results += history_adds_up(run_sql, places, build)
    for table in schema.tables():
        results += table_rules(run_sql, places, build, table)
    events, broken = bronze_audit.verify(run_sql, places, STREAM)
    results.append(Result(f"{places.audit}.platform_event", "audit_chain_intact", events, broken))
    return results


def failed(results: list[Result]) -> list[str]:
    """Output: one line for every check that did not pass."""
    return [f"{r.severity} {r.table} {r.rule_id}: {r.rows_failed} of {r.rows_checked}" for r in results if not r.passed]

