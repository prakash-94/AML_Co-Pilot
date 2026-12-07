"""The checks on the Silver tables, run after loading and written independently of the loader.

BLOCK checks are Silver's own promises: every Bronze row is accounted for (in Silver or in the
quarantine), every Silver row traces back to its Bronze row, keys are unique, every link points at a
real row, every design rule holds, no token is a raw personal value, and the audit chain is intact.
WARN checks describe the data: rows held back, repeated unique values, accounts without a holder.
"""

from aml_platform import model
from aml_platform.bronze import audit as bronze_audit
from aml_platform.quality.checks import Result
from aml_platform.quality.sql_rules import one_pass_query
from aml_platform.silver import FIXED, STREAM, Places, contract

WARN = "WARN"
TOKEN_LENGTH = 64  # a keyed SHA-256 fingerprint written in hexadecimal


def _labelled(run_sql, queries: list[tuple[str, str]]) -> dict[str, int]:
    """Input: (label, a query giving one count named n). Output: label -> count, in one question."""
    asked = " UNION ALL ".join(f"SELECT '{label}' AS label, {query}" for label, query in queries)
    return {row["label"]: int(row["n"]) for row in run_sql(asked)}


def _bronze_hashes(places: Places, feed: str) -> str:
    """Output: a query giving each distinct fingerprint of a feed's Bronze rows once."""
    return f"SELECT DISTINCT `record_hash` FROM {places.bronze_table(feed)}"


def accounting(run_sql, places: Places, unit: contract.Unit) -> list[Result]:
    """Output: for each table of the unit, the Bronze rows that are neither in it nor quarantined.

    Repeats of one row share a fingerprint, so they count once; the repeats are reported separately.
    """
    feed = f"'{unit.feed}'"
    quarantined = (
        f"SELECT DISTINCT `record_hash` FROM {places.quarantine} WHERE `feed_name` = {feed}"
    )
    results = []
    for part in unit.parts:
        found = _labelled(
            run_sql,
            [
                (
                    "rows",
                    f"count(*) AS n FROM ({_bronze_hashes(places, unit.feed)}) b",
                ),
                (
                    "lost",
                    (f"count(*) AS n FROM ({_bronze_hashes(places, unit.feed)}) b "
                    f"LEFT JOIN {places.table(part.full)} m ON m.`_record_hash` = b.`record_hash` "
                    f"LEFT JOIN ({quarantined}) q ON q.`record_hash` = b.`record_hash` "
                    "WHERE m.`_record_hash` IS NULL AND q.`record_hash` IS NULL"),
                ),
                (
                    "invented",
                    (f"count(*) AS n FROM {places.table(part.full)} m "
                    f"LEFT JOIN {places.bronze_table(unit.feed)} b ON b.`record_hash` = m.`_record_hash` "
                    "AND b.`source_file` = m.`_source_file` AND b.`batch_id` = m.`_batch_id` "
                    "WHERE b.`record_hash` IS NULL"),
                ),
            ],
        )
        results += [
            Result(part.full, "every_bronze_row_accounted_for", found["rows"], found["lost"]),
            Result(
                part.full, "every_silver_row_traces_to_bronze", _rows(run_sql, places, part), found["invented"]
            ),
        ]
    return results


def _rows(run_sql, places: Places, part: contract.Part) -> int:
    """Input: a Silver table. Output: how many rows it holds."""
    return int(run_sql(f"SELECT count(*) AS n FROM {places.table(part.full)}")[0]["n"])


def rules_held(run_sql, places: Places, part: contract.Part) -> list[Result]:
    """Output: for one table, the rows that break a required value or a design rule, in one pass."""
    conditions = [
        (f"required:{c.name}", f"`{c.name}` IS NULL") for c in part.columns if not c.nullable
    ]
    conditions += [
        (f"check:{number}", f"NOT ({check})") for number, check in enumerate(part.checks, 1)
    ]
    query, ids = one_pass_query(places.table(part.full), conditions)
    found = run_sql(query)[0]
    return [
        Result(part.full, rule, int(found["rows_checked"]), int(found[f"r{n}"]))
        for n, rule in enumerate(ids)
    ]


def keys_and_links(run_sql, places: Places, part: contract.Part) -> list[Result]:
    """Output: for one table, repeated keys and links that point at no row (both block)."""
    table, rows = places.table(part.full), _rows(run_sql, places, part)
    key = ", ".join(f"`{k}`" for k in part.key)
    queries = [
        (
            "key",
            (f"coalesce(sum(n - 1), 0) AS n FROM (SELECT count(*) AS n FROM {table} "
            f"GROUP BY {key} HAVING count(*) > 1) AS repeated"),
        )
    ]
    for number, link in enumerate(part.links):
        queries.append(
            (
                f"link{number}",
                (f"count(*) AS n FROM {table} a WHERE a.`{link.column}` IS NOT NULL AND NOT EXISTS "
                f"(SELECT 1 FROM {places.table(link.target)} p WHERE p.`{link.key}` = a.`{link.column}`)"),
            )
        )
    found = _labelled(run_sql, queries)
    results = [Result(part.full, "key_unique", rows, found["key"])]
    results += [
        Result(part.full, f"link:{link.column}->{link.target}", rows, found[f"link{n}"])
        for n, link in enumerate(part.links)
    ]
    return results


def repeated_unique_values(run_sql, places: Places, part: contract.Part) -> list[Result]:
    """Output: for one table, values the design says are unique that repeat (a warning)."""
    table_model = model.tables(places.data_model)[part.full]
    groups = [[c["name"]] for c in table_model["columns"] if c["unique"]] + table_model["unique"]
    results = []
    for group in groups:
        listed = ", ".join(f"`{c}`" for c in group)
        found = run_sql(
            f"SELECT coalesce(sum(n - 1), 0) AS n FROM (SELECT count(*) AS n FROM "
            f"{places.table(part.full)} WHERE {' AND '.join(f'`{c}` IS NOT NULL' for c in group)} "
            f"GROUP BY {listed} HAVING count(*) > 1) AS repeated"
        )[0]["n"]
        results.append(
            Result(part.full, f"unique:{'+'.join(group)}", _rows(run_sql, places, part), int(found), WARN)
        )
    return results


def tokens(run_sql, places: Places, unit: contract.Unit) -> list[Result]:
    """Output: for each protected column, tokens that are not a fingerprint, or equal a raw value."""
    results = []
    for part in unit.parts:
        for col in part.columns:
            if col.how != "token":
                continue
            table = places.table(part.full)
            found = _labelled(
                run_sql,
                [
                    (
                        "short",
                        (
                            f"count(*) AS n FROM {table} WHERE `{col.name}` IS NOT NULL "
                            f"AND length(`{col.name}`) <> {TOKEN_LENGTH}"
                        ),
                    ),
                    (
                        "raw",
                        (
                            f"count(*) AS n FROM {table} t JOIN (SELECT DISTINCT `{col.raw}` AS v "
                            f"FROM {places.bronze_table(unit.feed)}) b ON b.v = t.`{col.name}`"
                        ),
                    ),
                ],
            )
            results.append(
                Result(
                    part.full,
                    f"token_is_not_a_raw_value:{col.name}",
                    _rows(run_sql, places, part),
                    min(found["short"] + found["raw"], _rows(run_sql, places, part)),
                )
            )
    return results


def held_back(run_sql, places: Places, unit: contract.Unit) -> Result:
    """Output: how many of the feed's rows are still in the quarantine and not fixed (a warning)."""
    feed = f"'{unit.feed}'"
    found = _labelled(
        run_sql,
        [
            ("rows", f"count(*) AS n FROM ({_bronze_hashes(places, unit.feed)}) b"),
            (
                "held",
                (f"count(DISTINCT q.`record_hash`) AS n FROM {places.quarantine} q "
                f"LEFT JOIN {places.quarantine} f ON f.`record_hash` = q.`record_hash` "
                f"AND f.`resolution_status` = '{FIXED}' "
                f"WHERE q.`feed_name` = {feed} AND f.`record_hash` IS NULL"),
            ),
        ],
    )
    return Result(unit.main.full, "rows_held_in_quarantine", found["rows"], found["held"], WARN)


def relationships(run_sql, places: Places) -> list[Result]:
    """Output: accounts with no holder and customers with no account (warnings, never quarantine)."""
    holders = places.table("silver.account_holder")
    found = _labelled(
        run_sql,
        [
            ("accounts", f"count(*) AS n FROM {places.table('silver.account')}"),
            (
                "no_holder",
                (f"count(*) AS n FROM {places.table('silver.account')} a "
                f"LEFT JOIN (SELECT DISTINCT `account_id` FROM {holders}) h ON h.`account_id` = a.`account_id` "
                "WHERE h.`account_id` IS NULL"),
            ),
            ("customers", f"count(*) AS n FROM {places.table('silver.customer')}"),
            (
                "no_account",
                (f"count(*) AS n FROM {places.table('silver.customer')} c "
                f"LEFT JOIN (SELECT DISTINCT `customer_id` FROM {holders}) h ON h.`customer_id` = c.`customer_id` "
                "WHERE h.`customer_id` IS NULL"),
            ),
        ],
    )
    return [
        Result("silver.account", "account_has_a_holder", found["accounts"], found["no_holder"], WARN),
        Result("silver.customer", "customer_has_an_account", found["customers"], found["no_account"], WARN),
    ]


def run(run_sql, places: Places, feeds: tuple | None = None) -> list[Result]:
    """Input: a SQL runner, the places and optionally which feeds to check. Output: every result."""
    results = []
    for unit in contract.units(places.data_model):
        if feeds is not None and unit.feed not in feeds:
            continue
        results += accounting(run_sql, places, unit)
        results.append(held_back(run_sql, places, unit))
        results += tokens(run_sql, places, unit)
        for part in unit.parts:
            results += rules_held(run_sql, places, part)
            results += keys_and_links(run_sql, places, part)
            results += repeated_unique_values(run_sql, places, part)
    results += relationships(run_sql, places)
    events, broken = bronze_audit.verify(run_sql, places, STREAM)
    results.append(Result(f"{places.audit}.platform_event", "audit_chain_intact", events, broken))
    return results


def failed(results: list[Result]) -> list[str]:
    """Output: one line for every check that did not pass, of either kind."""
    return [
        f"{r.severity} {r.table} {r.rule_id}: {r.rows_failed} of {r.rows_checked}"
        for r in results
        if not r.passed
    ]


def as_records(results: list[Result], run_id: str) -> list[dict]:
    """Output: the results as rows of monitoring.data_quality_result."""
    return [
        {
            "run_id": run_id,
            "table_name": r.table,
            "rule_id": r.rule_id,
            "severity": r.severity,
            "rows_checked": r.rows_checked,
            "rows_failed": r.rows_failed,
            "passed": "true" if r.passed else "false",
        }
        for r in results
    ]
