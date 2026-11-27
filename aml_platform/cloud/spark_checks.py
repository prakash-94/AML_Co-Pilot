"""The core checks in Spark SQL: row counts, value types, required values, unique ids, links and every
CHECK rule of the model.

Temporary views turn the text files into typed tables, a stand-in for the future Silver step. The rule
queries themselves are the same text this computer runs (quality/sql_rules.py). The views use Spark-only
functions: the automatic tests cannot run them; they ran in the Databricks pilot.
"""

from aml_platform import model
from aml_platform.cloud.objects import first_value
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.storage import Layout
from aml_platform.quality.checks import Result
from aml_platform.quality.sql_rules import table_name, table_rule_queries

# A value is valid when it has this exact shape AND Spark can convert it.
SHAPES = {
    "INT": "^-?[0-9]+$",
    "BIGINT": "^-?[0-9]+$",
    "DATE": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
    "TIMESTAMP": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$",
}


def checked_tables() -> dict[str, dict]:
    """Output: the tables the checks cover: every table fed by a file, plus the three answer-key tables."""
    return {
        full: table
        for full, table in model.tables().items()
        if table["source_feed"]
        or (table["schema"] == "eval" and table["name"] in model.ANSWER_TABLES)
    }


def feed_of(table: dict) -> str:
    """Input: a table. Output: the name of the files that feed it."""
    return table["source_feed"] or table["name"]


def raw_views(layout: Layout) -> list[str]:
    """Output: one statement per set of files, creating a temporary view over their text columns."""
    sources = {}
    for table in checked_tables().values():
        folder = layout.landing if table["source_feed"] else layout.private / "eval"
        sources[feed_of(table)] = (folder / feed_of(table)).as_posix()
    return [
        f"CREATE OR REPLACE TEMP VIEW raw_{feed} AS SELECT * FROM parquet.`{path}`"
        for feed, path in sorted(sources.items())
    ]


def token(expression: str) -> str:
    """Input: a text expression. Output: the same stand-in token this computer's loader computes."""
    return f"concat('tok_', substr(sha2({expression}, 256), 1, 24))"


def column_expression(full: str, column: dict) -> str:
    """Input: a table and one of its columns. Output: the Spark SQL that produces the column from the files."""
    spec, name, kind = model.spec(), column["name"], column["type"]
    if name in spec.DERIVED_COLUMNS.get(full, set()):
        derived = {
            "event_date": "try_cast(substr(r.`event_ts`, 1, 10) AS DATE)",
            "session_date": "try_cast(substr(r.`session_ts`, 1, 10) AS DATE)",
            "amount_usd": "CAST(try_cast(r.`amount` AS DECIMAL(18,2)) * try_cast(fx.`rate` AS DECIMAL(18,8)) AS DECIMAL(18,2))",
            "fx_rate_date": "try_cast(fx.`rate_date` AS DATE)",
            "is_current": "r.`valid_to` IS NULL",
            "address_token": token("r.`street_address`"),
            "case_origin": "'SYNTHETIC_HISTORY'",
        }
        return derived[name]
    raw = name
    if model.tables()[full]["source_feed"]:
        raw = spec.RAW_NAMES_BY_TABLE.get((full, name), spec.RAW_NAMES.get(name, name))
    value = f"r.`{raw}`"
    if name.endswith("_token") and model.tables()[full]["source_feed"]:
        return token(value)
    if kind == "STRING" or kind.startswith("ARRAY"):
        return value
    return f"try_cast({value} AS {kind})"


def typed_view(full: str, table: dict) -> str:
    """Input: a table. Output: the statement creating its typed temporary view."""
    columns = ", ".join(f"{column_expression(full, c)} AS `{c['name']}`" for c in table["columns"])
    source = f"raw_{feed_of(table)} r"
    if full == "silver.payment_transaction":
        source += (
            " LEFT JOIN raw_fx_rate fx ON fx.`rate_date` = substr(r.`event_ts`, 1, 10) "
            "AND fx.`from_currency` = r.`currency_code`"
        )
    return f"CREATE OR REPLACE TEMP VIEW {table_name(full)} AS SELECT {columns} FROM {source}"


def invalid_values_query(full: str, table: dict) -> str | None:
    """Input: a table. Output: a query counting rows with a value that does not fit its type, or None."""
    spec, wrong = model.spec(), []
    for column in table["columns"]:
        kind, name = column["type"], column["name"]
        if (
            kind == "STRING"
            or kind.startswith("ARRAY")
            or name in spec.DERIVED_COLUMNS.get(full, set())
        ):
            continue
        raw = spec.RAW_NAMES_BY_TABLE.get((full, name), spec.RAW_NAMES.get(name, name))
        value = f"`{raw}`"
        if kind == "BOOLEAN":
            bad = f"{value} NOT IN ('true', 'false')"
        else:
            shape = SHAPES.get(kind)
            if kind.startswith("DECIMAL"):
                places = kind.rstrip(")").split(",")[1]
                shape = f"^-?[0-9]+([.][0-9]{{1,{places}}})?$"
            bad = f"NOT {value} RLIKE '{shape}' OR try_cast({value} AS {kind}) IS NULL"
        wrong.append(f"({value} IS NOT NULL AND ({bad}))")
    if not wrong:
        return None
    return f"SELECT count(*) FROM raw_{feed_of(table)} WHERE {' OR '.join(wrong)}"


def run(run_sql, layout: Layout, cfg: GeneratorConfig) -> list[Result]:
    """Input: a SQL runner, the dataset places and its settings. Output: the result of every core check."""
    tables, results = checked_tables(), []
    for statement in raw_views(layout):
        run_sql(statement)
    for full, table in tables.items():
        run_sql(typed_view(full, table))
    for full, table in tables.items():
        rows = int(first_value(run_sql(f"SELECT count(*) FROM {table_name(full)}")))
        query = invalid_values_query(full, table)
        invalid = int(first_value(run_sql(query))) if query else 0
        results.append(Result(full, "valid_types", rows, invalid))
        for rule_id, rule_query in table_rule_queries(full, table, tables):
            results.append(Result(full, rule_id, rows, int(first_value(run_sql(rule_query)))))
    for full, wanted in (
        ("silver.customer", cfg.customers),
        ("silver.account", cfg.accounts),
        ("silver.payment_transaction", cfg.payments),
    ):
        found = int(first_value(run_sql(f"SELECT count(*) FROM {table_name(full)}")))
        results.append(Result(full, f"row_count_is_{wanted}", wanted, abs(found - wanted)))
    return results


def disagreements(spark_results: list[Result], local_results: list[Result]) -> list[str]:
    """Input: results of the same rules from Spark and from the SQLite checker. Output: every difference."""
    local = {(r.table, r.rule_id): r.rows_failed for r in local_results}
    found = []
    for result in spark_results:
        other = local.get((result.table, result.rule_id))
        if other is None:
            found.append(f"{result.table} {result.rule_id}: only Spark ran it")
        elif (other == 0) != result.passed:
            found.append(
                f"{result.table} {result.rule_id}: Spark {result.rows_failed}, SQLite {other}"
            )
    return found
