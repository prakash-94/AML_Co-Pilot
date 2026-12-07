"""Builds the Silver tables from Bronze, one unit (a feed and its Silver tables) at a time.

For each unit it defines four stacked views, then writes from the last one:
  stage 1  Bronze rows not yet handled, every value typed, with lineage and "was this value bad" flags
  stage 2  the columns Silver works out (dates, dollar amounts, tokens) and repeat detection
  stage 3  the first rule a row fails that needs only the row itself
  stage 4  the rules that need other tables (an existing row with the key, a missing parent)
A row with no failed rule is written (once, even if it arrived several times); a row with a failed
rule goes to the quarantine with that rule and a reason, together with the raw row. Parents are
loaded before the units that point at them. Running it again handles only rows not yet handled.
"""

from aml_platform.bronze import contract as bronze_contract
from aml_platform.silver import (
    FIXED,
    FX_MAX_AGE_DAYS,
    LINEAGE_NAMES,
    MAX_PASSES,
    OPEN,
    WAITING,
    Places,
    contract,
    rules,
    transform,
)

STAGE = "silver_stage_{}"
FX_DAY = "silver_fx_day"
QUARANTINE_COLUMNS = (
    "quarantine_id",
    "feed_name",
    "source_batch_id",
    "record_hash",
    "rule_id",
    "reason",
    "raw_payload",
    "quarantined_at",
    "resolution_status",
)
CHECKED_TYPES = ("date", "timestamp", "decimal", "int", "bool")
USD = "'USD'"


def stage_one(unit: contract.Unit, places: Places) -> str:
    """Output: the view of the unit's Bronze rows still to handle, with every value typed."""
    typed, flags = [], []
    for col in unit.columns():
        if col.how == "derived":
            continue
        ref = f"b.`{col.raw}`"
        expression = transform.typed(col, ref)
        typed.append(f"{expression} AS `{col.name}`")
        if col.how in CHECKED_TYPES or col.by is not None:  # a listed identifier with no usable type is flagged too
            flags.append(
                f"CASE WHEN silver_text({ref}) IS NOT NULL AND {expression} IS NULL "
                f"THEN 1 ELSE 0 END AS `_bad_{col.name}`"
            )
        if col.how == "timestamp":
            flags.append(
                f"CASE WHEN silver_ts_naive({ref}) THEN 1 ELSE 0 END AS `_nozone_{col.name}`"
            )
    raw = ", ".join(f"b.`{c}`" for c in bronze_contract.feeds(places.data_model)[unit.feed])
    held = [
        f"(h{n}.`_record_hash` IS NOT NULL) AS `_in_{n}`" for n, _ in enumerate(unit.parts)
    ]
    carried = [
        "b.`batch_id` AS `_batch_id`",
        "b.`source_file` AS `_source_file`",
        "b.`record_hash` AS `_record_hash`",
        "b.`ingestion_status` AS `_status`",
        f"to_json(struct({raw})) AS `_payload`",
    ]
    joins = [
        f"LEFT JOIN {places.table(part.full)} h{n} ON h{n}.`_record_hash` = b.`record_hash`"
        for n, part in enumerate(unit.parts)
    ]
    # A row rejected for good is not looked at again; one waiting for its parent is.
    joins.append(
        f"LEFT JOIN {places.quarantine} q ON q.`feed_name` = {rules.sql_text(unit.feed)} "
        f"AND q.`record_hash` = b.`record_hash` AND q.`rule_id` NOT LIKE '{WAITING}%'"
    )
    missing = " OR ".join(f"h{n}.`_record_hash` IS NULL" for n, _ in enumerate(unit.parts))
    return (
        f"CREATE OR REPLACE TEMP VIEW {STAGE.format(1)} AS SELECT "
        + ", ".join([*typed, *flags, *carried, *held])
        + f" FROM {places.bronze_table(unit.feed)} b {' '.join(joins)} "
        f"WHERE q.`record_hash` IS NULL AND ({missing})"
    )


def exchange_views(places: Places) -> tuple[str, list[str], list[str]]:
    """Output: (the view finding each payment's rate day, the columns it adds, the joins it needs).

    The rate is the one of the payment's own day, or the latest earlier day within FX_MAX_AGE_DAYS
    (D-097); fx_rate_date records the day really used. No rate in that window leaves amount_usd empty.
    """
    rate_table = places.table("silver.fx_rate")
    day = "to_date(s.`event_ts`)"
    view = (
        f"CREATE OR REPLACE TEMP VIEW {FX_DAY} AS SELECT s.`transaction_id` AS `k`, "
        f"s.`_record_hash` AS `h`, max(f.`rate_date`) AS `day` FROM {STAGE.format(1)} s "
        f"JOIN {rate_table} f ON f.`from_currency` = s.`currency_code` AND f.`to_currency` = {USD} "
        f"AND f.`rate_date` <= {day} AND f.`rate_date` >= date_add({day}, -{FX_MAX_AGE_DAYS}) "
        f"GROUP BY s.`transaction_id`, s.`_record_hash`"
    )
    columns = [
        "d.`day` AS `fx_rate_date`",
        "CAST(round(v.`amount` * r.`rate`, 2) AS DECIMAL(18,2)) AS `amount_usd`",
    ]
    joins = [
        f"LEFT JOIN {FX_DAY} d ON d.`k` = v.`transaction_id` AND d.`h` = v.`_record_hash`",
        (f"LEFT JOIN {rate_table} r ON r.`from_currency` = v.`currency_code` "
        f"AND r.`to_currency` = {USD} AND r.`rate_date` = d.`day`"),
    ]
    return view, columns, joins


def stage_two(unit: contract.Unit, places: Places) -> list[str]:
    """Output: the statements that add the worked-out columns and the repeat detection."""
    statements, columns, joins = [], ["v.*"], []
    columns += [f"{expression} AS `{name}`" for name, expression in transform.derived(unit.feed)]
    if unit.feed == "payment_transaction":
        view, more, joined = exchange_views(places)
        statements.append(view)
        columns += more
        joins += joined
    key = ", ".join(f"v.`{k}`" for k in unit.main.key)
    columns += [
        f"min(v.`_record_hash`) OVER (PARTITION BY {key}) AS `_lo`",
        f"max(v.`_record_hash`) OVER (PARTITION BY {key}) AS `_hi`",
        (f"row_number() OVER (PARTITION BY {key}, v.`_record_hash` "
        f"ORDER BY v.`_source_file`, v.`_batch_id`) AS `_rn`"),
    ]
    statements.append(
        f"CREATE OR REPLACE TEMP VIEW {STAGE.format(2)} AS SELECT {', '.join(columns)} "
        f"FROM {STAGE.format(1)} v {' '.join(joins)}"
    )
    return statements


def views(unit: contract.Unit, places: Places) -> tuple[list[str], list[rules.Rule]]:
    """Output: (the statements that define the four stages, every rule the unit applies)."""
    local = rules.local_rules(unit)
    joins, linked = rules.linked_rules(unit, places)
    statements = [stage_one(unit, places), *stage_two(unit, places)]
    statements.append(
        f"CREATE OR REPLACE TEMP VIEW {STAGE.format(3)} AS SELECT s.*, "
        f"{rules.case_sql(local)} AS `_local` FROM {STAGE.format(2)} s"
    )
    statements.append(
        f"CREATE OR REPLACE TEMP VIEW {STAGE.format(4)} AS SELECT s.*, "
        f"coalesce(s.`_local`, {rules.case_sql(linked)}) AS `_reject` "
        f"FROM {STAGE.format(3)} s {' '.join(joins)}"
    )
    return statements, [*local, *linked]


def insert_sql(unit: contract.Unit, number: int, places: Places, run_id: str, now: str) -> str:
    """Input: a unit, which of its tables, the run id and time. Output: the INSERT for that table.

    Only rows that passed every rule, once each, and that this table does not hold yet.
    """
    part = unit.parts[number]
    names = [c.name for c in part.columns]
    listed = ", ".join(f"`{n}`" for n in [*names, *LINEAGE_NAMES])
    chosen = ", ".join(
        [
            *(f"`{n}`" for n in names),
            "`_batch_id`",
            "`_source_file`",
            "`_record_hash`",
            rules.sql_text(run_id),
            f"try_cast({rules.sql_text(now)} AS TIMESTAMP)",
        ]
    )
    return (
        f"INSERT INTO {places.table(part.full)} ({listed}) SELECT {chosen} "
        f"FROM {STAGE.format(4)} WHERE `_reject` IS NULL AND `_rn` = 1 AND NOT `_in_{number}`"
    )


def quarantine_sql(unit: contract.Unit, places: Places, all_rules: list[rules.Rule], now: str) -> str:
    """Output: the INSERT that quarantines every rejected row not already quarantined for that rule."""
    feed = rules.sql_text(unit.feed)
    identity = f"concat_ws('|', {feed}, s.`_record_hash`, s.`_reject`, 'OPEN')"
    chosen = [
        f"concat('QRN_', upper(substr(sha2({identity}, 256), 1, 16)))",
        feed,
        "s.`_batch_id`",
        "s.`_record_hash`",
        "s.`_reject`",
        rules.reason_sql(all_rules, "s.`_reject`"),
        "s.`_payload`",
        f"try_cast({rules.sql_text(now)} AS TIMESTAMP)",
        f"'{OPEN}'",
    ]
    return (
        f"INSERT INTO {places.quarantine} ({', '.join(f'`{c}`' for c in QUARANTINE_COLUMNS)}) "
        f"SELECT {', '.join(chosen)} FROM {STAGE.format(4)} s "
        f"LEFT JOIN {places.quarantine} q ON q.`feed_name` = {feed} AND q.`record_hash` = s.`_record_hash` "
        f"AND q.`rule_id` = s.`_reject` AND q.`resolution_status` = '{OPEN}' "
        f"WHERE s.`_reject` IS NOT NULL AND s.`_rn` = 1 AND q.`record_hash` IS NULL"
    )


def fixed_sql(unit: contract.Unit, places: Places, now: str) -> str:
    """Output: the INSERT that notes, for each waiting row now in Silver, that it is fixed.

    The quarantine is only ever added to: a fixed row is a new line, and the old one stays.
    """
    feed = rules.sql_text(unit.feed)
    identity = f"concat_ws('|', q.`feed_name`, q.`record_hash`, q.`rule_id`, '{FIXED}')"
    chosen = [
        f"concat('QRN_', upper(substr(sha2({identity}, 256), 1, 16)))",
        "q.`feed_name`",
        "q.`source_batch_id`",
        "q.`record_hash`",
        "q.`rule_id`",
        "'The missing parent arrived and the row was loaded'",
        "q.`raw_payload`",
        f"try_cast({rules.sql_text(now)} AS TIMESTAMP)",
        f"'{FIXED}'",
    ]
    return (
        f"INSERT INTO {places.quarantine} ({', '.join(f'`{c}`' for c in QUARANTINE_COLUMNS)}) "
        f"SELECT {', '.join(chosen)} FROM {places.quarantine} q "
        f"JOIN {places.table(unit.main.full)} m ON m.`_record_hash` = q.`record_hash` "
        f"LEFT JOIN {places.quarantine} f ON f.`record_hash` = q.`record_hash` "
        f"AND f.`resolution_status` = '{FIXED}' "
        f"WHERE q.`feed_name` = {feed} AND q.`resolution_status` = '{OPEN}' AND f.`record_hash` IS NULL"
    )


def _count(run_sql, table: str, where: str = "1 = 1") -> int:
    """Input: a table and a condition. Output: how many rows meet it."""
    return int(run_sql(f"SELECT count(*) AS n FROM {table} WHERE {where}")[0]["n"])


def _outcome(seen: int, loaded: int, repeats: int, added: int, fixed: int, by_rule: dict) -> dict:
    """Input: what one unit's build counted. Output: it under the names the summary uses."""
    return {
        "bronze_rows_seen": seen,
        "loaded": loaded,
        "repeats_collapsed": repeats,
        "rejected": sum(by_rule.values()),
        "newly_quarantined": added,
        "fixed": fixed,
        "by_rule": by_rule,
    }


def build_unit(run_sql, places: Places, unit: contract.Unit, run_id: str, now: str) -> dict:
    """Handles every Bronze row of one unit that is not handled yet. Output: what happened to them."""
    statements, all_rules = views(unit, places)
    for statement in statements:
        run_sql(statement)
    held = " AND ".join(f"`_in_{n}`" for n, _ in enumerate(unit.parts))
    seen = run_sql(
        "SELECT count(*) AS seen, "
        f"coalesce(sum(CASE WHEN `_reject` IS NULL AND `_rn` = 1 AND NOT ({held}) THEN 1 ELSE 0 END), 0) AS to_load, "
        "coalesce(sum(CASE WHEN `_rn` > 1 THEN 1 ELSE 0 END), 0) AS repeats "
        f"FROM {STAGE.format(4)}"
    )[0]
    main, feed = places.table(unit.main.full), rules.sql_text(unit.feed)
    quarantined = _count(run_sql, places.quarantine, f"`feed_name` = {feed}")
    if int(seen["seen"]) == 0 and quarantined == 0:
        # Nothing new and nothing waiting: no further question is needed. Each one costs time on Databricks.
        return _outcome(0, 0, 0, 0, 0, {})
    before, loaded, last = _count(run_sql, main), 0, 1
    # A table that points at itself can need more passes: each pass unlocks the rows that point at it.
    for number in range(MAX_PASSES if unit.self_linked else 1):
        if (number == 0 and int(seen["to_load"]) == 0) or last == 0:
            break
        for table_number, _part in enumerate(unit.parts):
            run_sql(insert_sql(unit, table_number, places, run_id, now))
        total = _count(run_sql, main) - before
        last, loaded = total - loaded, total
    by_rule = {
        row["rule"]: int(row["n"])
        for row in run_sql(
            f"SELECT `_reject` AS rule, count(*) AS n FROM {STAGE.format(4)} "
            "WHERE `_reject` IS NOT NULL AND `_rn` = 1 GROUP BY `_reject`"
        )
    }
    added = 0
    if by_rule:
        run_sql(quarantine_sql(unit, places, all_rules, now))
        added = _count(run_sql, places.quarantine, f"`feed_name` = {feed}") - quarantined
    fixed = 0
    if quarantined + added:
        done = f"`feed_name` = {feed} AND `resolution_status` = '{FIXED}'"
        fixed_before = _count(run_sql, places.quarantine, done)
        run_sql(fixed_sql(unit, places, now))
        fixed = _count(run_sql, places.quarantine, done) - fixed_before
    return _outcome(int(seen["seen"]), loaded, int(seen["repeats"]), added, fixed, by_rule)


def build(run_sql, places: Places, run_id: str, now: str, feeds=None, say=lambda message: None) -> dict:
    """Input: a SQL runner, the places, the run id and time, and optionally which feeds to build.

    Output: feed -> what happened to its rows. Units are built parents first.
    """
    done = {}
    for unit in contract.units(places.data_model):
        if feeds is not None and unit.feed not in feeds:
            continue
        done[unit.feed] = build_unit(run_sql, places, unit, run_id, now)
        say(f"silver {unit.feed}: {done[unit.feed]}")
    return done
