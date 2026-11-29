"""The checks on the Bronze tables (D-092).

BLOCK checks are Bronze's own promises: every released row is there exactly once, in a table of the
agreed shape, and the audit trail is intact. WARN checks describe the data that arrived (repeats,
empty required values, broken links). Bronze keeps such rows; Silver will deal with them.
"""

from aml_platform.bronze import METADATA, OK, Places, audit, contract
from aml_platform.quality.checks import Result
from aml_platform.quality.sql_rules import one_pass_query

WARN = "WARN"


def _name(places: Places, feed: str) -> str:
    """Output: the short name a result is filed under, such as 'bronze.customer_raw'."""
    return f"{places.tables}.{feed}_raw"


def counts(run_sql, places: Places, feed: str, released: dict[str, int]) -> list[Result]:
    """Input: a feed and its released files with their rows. Output: row count, loaded-once and status."""
    name = _name(places, feed)
    rows = run_sql(
        f"SELECT source_file, ingestion_status, count(*) AS n FROM {places.table(feed)} "
        f"GROUP BY source_file, ingestion_status"
    )
    found, not_ok = {}, 0
    for row in rows:
        found[row["source_file"]] = found.get(row["source_file"], 0) + int(row["n"])
        not_ok += int(row["n"]) if row["ingestion_status"] != OK else 0
    expected, total = sum(released.values()), sum(found.values())
    every = set(released) | set(found)
    # A file that is missing, doubled, short or never released counts as one wrong file.
    # A released file with no rows rightly has none here; a file never released must have none.
    wrong = sum(released.get(source, 0) != found.get(source, 0) for source in every)
    return [
        Result(name, "row_count", max(expected, total), abs(expected - total)),
        Result(name, "each_released_file_loaded_once", len(every), wrong),
        Result(name, "every_row_status_ok", total, not_ok, WARN),
    ]


def schema(run_sql, places: Places, feed: str) -> Result:
    """Output: whether the table has exactly the feed's columns as text, plus the metadata columns."""
    wanted = [(c, "string") for c in contract.feeds()[feed]]
    wanted += [(column, kind.lower()) for column, kind, _ in METADATA]
    described = run_sql(f"DESCRIBE TABLE {places.table(feed)}")
    found = []
    for row in described:
        # A blank or '#' line starts the extra sections Databricks adds below the columns.
        if not row.get("col_name") or str(row["col_name"]).startswith("#"):
            break
        found.append((row["col_name"], str(row["data_type"]).lower()))
    different = sum(a != b for a, b in zip(wanted, found)) + abs(len(wanted) - len(found))
    return Result(_name(places, feed), "schema", max(len(wanted), len(found)), different)


def _counts_by_label(run_sql, queries: list[tuple[str, str]]) -> dict[str, int]:
    """Input: (label, query giving one count named n). Output: label -> count, in one question."""
    asked = " UNION ALL ".join(f"SELECT '{label}' AS label, {query}" for label, query in queries)
    return {row["label"]: int(row["n"]) for row in run_sql(asked)}


def _repeats(table: str, columns: str) -> str:
    """Output: the count of rows that repeat an earlier row's values in these columns."""
    return (
        f"coalesce(sum(n - 1), 0) AS n FROM (SELECT count(*) AS n FROM {table} "
        f"GROUP BY {columns} HAVING count(*) > 1) AS repeated"
    )


def duplicates(run_sql, places: Places, feed: str, rows: int) -> list[Result]:
    """Output: source rows that are identical, and source rows that repeat an id."""
    table = places.table(feed)
    key = ", ".join(f"`{c}`" for c in contract.keys()[feed])
    found = _counts_by_label(
        run_sql,
        [("identical", _repeats(table, "`record_hash`")), ("same_id", _repeats(table, key))],
    )
    name = _name(places, feed)
    return [
        Result(name, "identical_source_rows", rows, found["identical"], WARN),
        Result(name, "repeated_source_id", rows, found["same_id"], WARN),
    ]


def required_values(run_sql, places: Places, feed: str) -> list[Result]:
    """Output: for each required column, the rows where it is empty."""
    columns = contract.required()[feed]
    if not columns:
        return []
    conditions = [(f"required:{c}", f"`{c}` IS NULL OR trim(`{c}`) = ''") for c in columns]
    query, rule_ids = one_pass_query(places.table(feed), conditions)
    found = run_sql(query)[0]
    return [
        Result(_name(places, feed), rule, int(found["rows_checked"]), int(found[f"r{n}"]), WARN)
        for n, rule in enumerate(rule_ids)
    ]


def links(run_sql, places: Places, feed: str, rows: int, feeds: tuple) -> list[Result]:
    """Output: for each link from this feed, the rows whose target is not in the target table."""
    mine = [link for link in contract.links() if link[0] == feed and link[2] in feeds]
    if not mine:
        return []
    found = _counts_by_label(
        run_sql,
        [
            (
                f"r{number}",
                (
                    f"count(*) AS n FROM {places.table(feed)} a WHERE a.`{column}` IS NOT NULL "
                    f"AND NOT EXISTS (SELECT 1 FROM {places.table(target)} b "
                    f"WHERE b.`{key}` = a.`{column}`)"
                ),
            )
            for number, (_, column, target, key) in enumerate(mine)
        ],
    )
    return [
        Result(_name(places, feed), f"link:{column}->{target}", rows, found[f"r{n}"], WARN)
        for n, (_, column, target, _) in enumerate(mine)
    ]


def run(run_sql, places: Places, released: list[dict], feeds: tuple | None = None) -> list[Result]:
    """Input: a SQL runner, the places, the released files and optionally which feeds to check.

    Output: every check's result.
    """
    feeds, results = feeds or tuple(contract.feeds()), []
    for feed in feeds:
        files = {e["path"]: e["rows"] for e in released if e["feed"] == feed}
        counted = counts(run_sql, places, feed, files)
        rows = counted[2].rows_checked
        results += counted
        results.append(schema(run_sql, places, feed))
        results += duplicates(run_sql, places, feed, rows)
        results += required_values(run_sql, places, feed)
        results += links(run_sql, places, feed, rows, feeds)
    events, broken = audit.verify(run_sql, places)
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
