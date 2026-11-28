"""The core checks in Spark SQL: row counts, value types, required values, unique ids, links and every
CHECK rule of the model.

Each question to Spark costs about the same time however small, so everything that looks at one row at
a time (required values, CHECK rules, types, row count) is asked in ONE pass per table (D-077). When a
part is added, those rules judge the new rows only; earlier rows were judged before, and their files
cannot have changed (D-075). Unique ids and links always look at all the data.

Temporary views turn the text files into typed tables, a stand-in for the future Silver step. The rule
queries themselves are the same text this computer runs (quality/sql_rules.py). The views use Spark-only
functions: the automatic tests cannot run them; they ran in the Databricks pilot.
"""

from aml_platform import model
from aml_platform.cloud.objects import first_value
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.storage import Layout
from aml_platform.quality.checks import Result
from aml_platform.quality.sql_rules import (
    one_pass_query,
    row_conditions,
    set_rule_queries,
    table_name,
)

# Two columns added to every typed view, beside the model's own.
INVALID, FOLDER = "aml_invalid", "aml_batch"
ROW_COUNTS = (
    ("silver.customer", "customers"),
    ("silver.account", "accounts"),
    ("silver.payment_transaction", "payments"),
)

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


def invalid_condition(full: str, table: dict) -> str | None:
    """Input: a table. Output: a condition true for a row with a value that does not fit its type.

    It reads the text columns of the files, before they are converted. None when every column is text.
    """
    spec, wrong = model.spec(), []
    for column in table["columns"]:
        kind, name = column["type"], column["name"]
        if (
            kind == "STRING"
            or kind.startswith("ARRAY")
            or name in spec.DERIVED_COLUMNS.get(full, set())
        ):
            continue
        raw = name
        if table["source_feed"]:
            raw = spec.RAW_NAMES_BY_TABLE.get((full, name), spec.RAW_NAMES.get(name, name))
        wrong.append(value_is_wrong(f"r.`{raw}`", kind))
    return " OR ".join(wrong) or None


def value_is_wrong(value: str, kind: str) -> str:
    """Input: a text value and a type. Output: a condition true when a present value does not fit."""
    if kind == "BOOLEAN":
        bad = f"{value} NOT IN ('true', 'false')"
    else:
        shape = SHAPES.get(kind)
        if kind.startswith("DECIMAL"):
            places = kind.rstrip(")").split(",")[1]
            shape = f"^-?[0-9]+([.][0-9]{{1,{places}}})?$"
        bad = f"NOT {value} RLIKE '{shape}' OR try_cast({value} AS {kind}) IS NULL"
    return f"({value} IS NOT NULL AND ({bad}))"


def typed_view(full: str, table: dict) -> str:
    """Input: a table. Output: the statement creating its typed temporary view.

    Beside the model's columns it holds whether the row has a badly typed value, and the number of the
    folder the row came from, which Spark reads from the folder's name (batch=0001).
    """
    columns = ", ".join(f"{column_expression(full, c)} AS `{c['name']}`" for c in table["columns"])
    columns += f", coalesce(({invalid_condition(full, table) or 'false'}), true) AS `{INVALID}`"
    columns += f", CAST(r.`batch` AS INT) AS `{FOLDER}`"
    source = f"raw_{feed_of(table)} r"
    if full == "silver.payment_transaction":
        source += (
            " LEFT JOIN raw_fx_rate fx ON fx.`rate_date` = substr(r.`event_ts`, 1, 10) "
            "AND fx.`from_currency` = r.`currency_code`"
        )
    return f"CREATE OR REPLACE TEMP VIEW {table_name(full)} AS SELECT {columns} FROM {source}"


def table_pass(full: str, table: dict, folders: list[int] | None) -> tuple[str, list[str]]:
    """Input: a table and the folders whose rows to judge (None: all). Output: its one-pass query."""
    conditions = [("valid_types", f"`{INVALID}`"), *row_conditions(table)]
    where = None
    if folders is not None:
        where = f"`{FOLDER}` IN ({', '.join(str(int(n)) for n in folders)})"
    return one_pass_query(table_name(full), conditions, where)


def run(
    run_sql,
    layout: Layout,
    cfg: GeneratorConfig,
    parts: int = 1,
    new_folders: list[int] | None = None,
) -> list[Result]:
    """Input: a SQL runner, the dataset places, its recipe, how many parts it has and, when adding,
    the folders of the new parts.

    Output: the result of every core check. With new_folders, row-by-row rules judge those rows only;
    unique ids, links and the dataset's row counts always use all the data.
    """
    tables, results, whole = checked_tables(), [], cfg.whole_dataset(parts)
    for statement in raw_views(layout):
        run_sql(statement)
    for full, table in tables.items():
        run_sql(typed_view(full, table))
    rows = {}
    for full, table in tables.items():
        query, rule_ids = table_pass(full, table, new_folders)
        found = run_sql(query)[0]
        rows[full] = int(found["rows_checked"])
        for number, rule_id in enumerate(rule_ids):
            results.append(Result(full, rule_id, rows[full], int(found[f"r{number}"])))
        for rule_id, rule_query in set_rule_queries(full, table, tables):
            results.append(
                Result(full, rule_id, rows[full], int(first_value(run_sql(rule_query))))
            )
    for full, size in ROW_COUNTS:
        wanted, found = getattr(whole, size), rows[full]
        if new_folders is not None:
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
