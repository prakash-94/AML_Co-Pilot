"""Creates the few Databricks objects a dataset needs and loads its small tables. It never drops,
replaces, overwrites or deletes anything.

run_sql below is any function that takes one SQL statement and returns its rows as dictionaries.
"""

from aml_platform import model
from aml_platform.cloud import DATASETS, MARKER, RETIRED_CATALOGS, VOLUMES
from aml_platform.generator.storage import Layout, read_rows

SCHEMAS = ("landing", "eval", "monitoring")
ANSWER_TABLES = ("eval.scenario", "eval.scenario_entity", "eval.scenario_record")
# table -> (folder of result files, the columns that identify a row)
RESULT_TABLES = {
    "monitoring.pipeline_run": ("monitoring/pipeline_run", ("run_id",)),
    "monitoring.data_quality_result": (
        "monitoring/data_quality_result",
        ("run_id", "table_name", "rule_id"),
    ),
    "eval.leakage_check": (
        "eval/_results/leakage_check",
        ("check_run_id", "check_name", "feature_name"),
    ),
}


class ProvisionError(RuntimeError):
    """The workspace is not in a state this code may safely change."""


def full(catalog: str, name: str) -> str:
    """Input: a catalog and 'schema.table'. Output: the full name."""
    return f"{catalog}.{name}"


def first_value(rows: list[dict]):
    """Input: the rows of a one-value query. Output: that value."""
    return next(iter(rows[0].values()))


def count(run_sql, source: str) -> int:
    """Input: a table name or parquet reference. Output: its number of rows."""
    return int(first_value(run_sql(f"SELECT count(*) AS n FROM {source}")))


def ensure_catalog(run_sql, catalog: str, create: bool) -> str:
    """Creates a test catalog, or confirms the existing one is ours. Output: what happened.

    Raises ProvisionError for a catalog that is not one of this code's test catalogs, for an
    unexpected aml_platform_* catalog, for a same-named catalog without our mark, or for a missing
    catalog when create is False.
    """
    ours = {dataset["catalog"] for dataset in DATASETS.values()}
    if catalog not in ours:
        raise ProvisionError(f"{catalog} is not a catalog this code may use. Nothing was changed.")
    names = [next(iter(row.values())) for row in run_sql("SHOW CATALOGS")]
    expected = ours | set(RETIRED_CATALOGS)
    others = sorted(n for n in names if n.startswith("aml_platform") and n not in expected)
    if others:
        raise ProvisionError(
            f"unexpected catalog(s) already exist: {', '.join(others)}. Ask the owner."
        )
    if catalog in names:
        described = run_sql(f"DESCRIBE CATALOG EXTENDED {catalog}")
        if not any(MARKER in map(str, row.values()) for row in described):
            raise ProvisionError(
                f"{catalog} exists but was not created by this code. Nothing was changed."
            )
        return "catalog already made by this code"
    if not create:
        raise ProvisionError(f"{catalog} does not exist. Run the earlier step first.")
    run_sql(f"CREATE CATALOG {catalog} COMMENT '{MARKER}'")
    return "catalog created"


def create_table_statement(catalog: str, name: str) -> str:
    """Input: a catalog and 'schema.table' from the model. Output: the statement that creates it, with NOT NULL columns."""
    table = model.tables()[name]
    columns = ", ".join(
        f"`{c['name']}` {c['type']}{'' if c['nullable'] else ' NOT NULL'}" for c in table["columns"]
    )
    return f"CREATE TABLE {full(catalog, name)} ({columns}) USING DELTA"


def ensure_table(run_sql, catalog: str, name: str) -> None:
    """Creates a table when missing, then adds whichever of its CHECK rules are missing.

    Checked separately so that a run that stopped between the two steps is completed, not trusted.
    """
    schema, short = name.split(".")
    existing = {row.get("tableName") for row in run_sql(f"SHOW TABLES IN {catalog}.{schema}")}
    if short not in existing:
        run_sql(create_table_statement(catalog, name))
    present = {
        str(row.get("key", "")).lower()
        for row in run_sql(f"SHOW TBLPROPERTIES {full(catalog, name)}")
    }
    for number, rule in enumerate(model.tables()[name]["checks"], 1):
        constraint = f"{short}_check_{number}"
        if f"delta.constraints.{constraint}" not in present:
            run_sql(
                f"ALTER TABLE {full(catalog, name)} ADD CONSTRAINT {constraint} CHECK ({rule})"
            )


def provision(run_sql, catalog: str, create_catalog: bool) -> str:
    """Makes sure one dataset's catalog, schemas, volumes and tables exist. Output: the catalog's state."""
    state = ensure_catalog(run_sql, catalog, create_catalog)
    for schema in SCHEMAS:
        run_sql(f"CREATE SCHEMA IF NOT EXISTS {catalog}.{schema}")
    for schema, volume in VOLUMES.items():
        run_sql(f"CREATE VOLUME IF NOT EXISTS {catalog}.{schema}.{volume}")
    for name in (*ANSWER_TABLES, *RESULT_TABLES):
        ensure_table(run_sql, catalog, name)
    return state


def typed_select(name: str) -> str:
    """Input: 'schema.table'. Output: the select list that turns text columns into the table's types."""
    return ", ".join(
        f"`{c['name']}`"
        if c["type"] == "STRING"
        else f"try_cast(`{c['name']}` AS {c['type']}) AS `{c['name']}`"
        for c in model.tables()[name]["columns"]
    )


def load_answers(run_sql, catalog: str, layout: Layout) -> dict[str, int]:
    """Adds the answer-key rows that are not in their tables yet. Output: table -> rows.

    A new part adds rows; rows already loaded are matched by their key and left alone. Raises
    ProvisionError when a table then holds a different number of rows than all the files.
    """
    loaded = {}
    for name in ANSWER_TABLES:
        source = f"parquet.`{(layout.private / 'eval' / name.split('.')[1]).as_posix()}`"
        wanted = count(run_sql, source)
        keys = [c["name"] for c in model.tables()[name]["columns"] if c["pk"]]
        same = " AND ".join(f"t.`{k}` = s.`{k}`" for k in keys)
        run_sql(
            f"INSERT INTO {full(catalog, name)} SELECT {typed_select(name)} FROM {source} AS s "
            f"WHERE NOT EXISTS (SELECT 1 FROM {full(catalog, name)} AS t WHERE {same})"
        )
        found = count(run_sql, full(catalog, name))
        if found != wanted:
            raise ProvisionError(
                f"{full(catalog, name)} holds {found} rows but the files hold {wanted}"
            )
        loaded[name] = found
    return loaded


def load_results(spark, run_sql, catalog: str, layout: Layout) -> dict[str, int]:
    """Adds run records and check results that are not in their tables yet. Output: table -> rows now.

    Only inserts. These files are small, so they are read here and handed to Spark, which avoids relying
    on how Spark lists folders whose names begin with an underscore.
    """
    totals = {}
    for name, (folder, keys) in RESULT_TABLES.items():
        rows = [
            r
            for path in sorted((layout.private / folder).glob("*.parquet"))
            for r in read_rows(path)
        ]
        columns = [c["name"] for c in model.tables()[name]["columns"]]
        if rows:
            schema = ", ".join(f"`{c}` STRING" for c in columns)
            incoming = spark.createDataFrame([tuple(r[c] for c in columns) for r in rows], schema)
            incoming.createOrReplaceTempView("incoming_results")
            same = " AND ".join(f"t.`{k}` = s.`{k}`" for k in keys)
            run_sql(
                f"INSERT INTO {full(catalog, name)} SELECT {typed_select(name)} "
                f"FROM incoming_results s "
                f"WHERE NOT EXISTS (SELECT 1 FROM {full(catalog, name)} t WHERE {same})"
            )
        totals[name] = count(run_sql, full(catalog, name))
    return totals


def table_sizes(run_sql, catalog: str) -> dict[str, int]:
    """Output: table -> bytes of its current data, as Databricks reports them."""
    return {
        name: int(run_sql(f"DESCRIBE DETAIL {full(catalog, name)}")[0]["sizeInBytes"])
        for name in (*ANSWER_TABLES, *RESULT_TABLES)
    }
