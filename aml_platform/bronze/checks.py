"""The checks on the Bronze tables (D-092, D-095).

BLOCK checks are Bronze's own promises: every released row is there exactly once, with exactly the
values its source file has, in a table of the agreed shape, and the audit trail is intact. WARN
checks describe the data that arrived (repeats, empty required values, broken links). Bronze keeps
such rows; Silver will deal with them.
"""

from pathlib import Path

from aml_platform.bronze import METADATA, OK, Places, audit, contract, loader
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
    wanted = [(c, "string") for c in contract.feeds(places.data_model)[feed]]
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


def difference_query(sent: str, kept: str, columns: list[str]) -> str:
    """Input: a query giving the rows sent, one giving the rows kept, and the columns of both.

    Output: a query giving one row: missing = rows sent with no identical row kept, extra = rows
    kept with no identical row sent. Whole rows are compared, and repeats are counted: grouping puts
    equal rows together, an empty value only with an empty value and a missing one with a missing one.
    """
    listed = ", ".join(f"`{c}`" for c in columns)
    return (
        "SELECT coalesce(sum(CASE WHEN balance > 0 THEN balance ELSE 0 END), 0) AS missing, "
        "coalesce(sum(CASE WHEN balance < 0 THEN 0 - balance ELSE 0 END), 0) AS extra "
        "FROM (SELECT sum(aml_side) AS balance FROM ("
        f"SELECT {listed}, 1 AS aml_side FROM ({sent}) AS sent "
        f"UNION ALL SELECT {listed}, -1 AS aml_side FROM ({kept}) AS kept"
        f") AS both_sides GROUP BY {listed}) AS grouped"
    )


def _source_select(entry: dict, found: list[str], files: Path) -> str:
    """Output: one file's rows as Bronze must hold them, read directly from the file.

    It does not reuse the loader's expressions for the source columns: a check must not repeat the
    mistake it is looking for.
    """
    expected = contract.feeds(entry.get("data_model", "DM1"))[entry["feed"]]
    chosen = [f"`{c}`" if c in found else f"CAST(NULL AS STRING) AS `{c}`" for c in expected]
    extra = [c for c in found if c not in expected]
    chosen.append(f"'{entry['path']}' AS `source_file`")
    kept_aside = f"to_json(struct({', '.join(f'`{c}`' for c in extra)}))" if extra else None
    chosen.append(f"{kept_aside or 'CAST(NULL AS STRING)'} AS `rescued_data`")
    return f"SELECT {', '.join(chosen)} FROM parquet.`{(files / entry['path']).as_posix()}`"


def values(
    run_sql, places: Places, feed: str, released: list[dict], files: Path, rows: int
) -> Result:
    """Input: a feed, its released files, the input folder and the rows its table holds.

    Output: whether the table holds exactly the rows of its source files: every source column, the
    unexpected values kept aside, and the file each row names. A released file that can no longer be
    verified is not compared, so any rows kept from it count as unconfirmed (D-006).
    """
    columns = [*contract.feeds(places.data_model)[feed], "source_file", "rescued_data"]
    selects, sent = [], 0
    for entry in released:
        found, problem = loader.verify_file(entry, files)
        if not problem and entry["rows"]:
            selects.append(_source_select(entry, found, files))
            sent += entry["rows"]
    nothing = ", ".join(f"CAST(NULL AS STRING) AS `{c}`" for c in columns)
    source = " UNION ALL ".join(selects) or f"SELECT {nothing} WHERE 1 = 0"
    listed = ", ".join(f"`{c}`" for c in columns)
    found = run_sql(
        difference_query(source, f"SELECT {listed} FROM {places.table(feed)}", columns)
    )[0]
    wrong = max(int(found["missing"]), int(found["extra"]))
    return Result(_name(places, feed), "values_match_source", max(sent, rows), wrong)


# Made-up rows with known differences, to show where it runs that the comparison can fail.
PROOF_COLUMNS = ("v1", "v2", "source_file")
PROOF_SENT = (("a", "x"), ("b", None), ("c", "y"), ("d", "z"), ("d", "z"))
# b: missing became empty. c: a capital letter. d: one of two equal rows is gone.
PROOF_KEPT = (("a", "x"), ("b", ""), ("c", "Y"), ("d", "z"))
PROOF_EXPECTED = {"missing": 3, "extra": 2}


def _made_up(rows: tuple) -> str:
    """Output: a query giving made-up rows. Only the fixed values above are passed in."""
    text = lambda v: "CAST(NULL AS STRING)" if v is None else f"'{v}'"
    return " UNION ALL ".join(
        "SELECT " + ", ".join(f"{text(v)} AS `{c}`" for c, v in zip(PROOF_COLUMNS, (*row, "f")))
        for row in rows
    )


def value_check_proof(run_sql) -> dict:
    """Input: a SQL runner. Output: {"ok": bool, "expected": {...}, "found": {...}}.

    ok is True only when the comparison counts exactly the planted differences. Nothing is saved.
    """
    row = run_sql(
        difference_query(_made_up(PROOF_SENT), _made_up(PROOF_KEPT), list(PROOF_COLUMNS))
    )[0]
    found = {name: int(row[name]) for name in PROOF_EXPECTED}
    return {"ok": found == PROOF_EXPECTED, "expected": PROOF_EXPECTED, "found": found}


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
    key = ", ".join(f"`{c}`" for c in contract.keys(places.data_model)[feed])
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
    columns = contract.required(places.data_model)[feed]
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
    mine = [link for link in contract.links(places.data_model) if link[0] == feed and link[2] in feeds]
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


def run(
    run_sql, places: Places, released: list[dict], files: Path, feeds: tuple | None = None
) -> list[Result]:
    """Input: a SQL runner, the places, the released files, the input folder holding them and
    optionally which feeds to check.

    Output: every check's result.
    """
    feeds, results = feeds or tuple(contract.feeds(places.data_model)), []
    for feed in feeds:
        mine = [e for e in released if e["feed"] == feed]
        counted = counts(run_sql, places, feed, {e["path"]: e["rows"] for e in mine})
        rows = counted[2].rows_checked
        results += counted
        results.append(values(run_sql, places, feed, mine, files, rows))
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
