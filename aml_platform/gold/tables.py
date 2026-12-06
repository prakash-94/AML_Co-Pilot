"""The tables Gold needs: created from the definitions, never dropped, replaced or emptied.

run_sql is any function that takes one SQL statement and returns its rows as dictionaries. Silver is
never created or changed here; only the practice area also gets made-up Silver tables of its own.
"""

from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import objects
from aml_platform.gold import Places, schema
from aml_platform.silver import contract as silver_contract
from aml_platform.silver import tables as silver_tables

RECORDS = ("pipeline_run", "data_quality_result")
BUILD_LOG = (
    ("build", "INT", False),
    ("fingerprint", "STRING", False),
    ("feature_set_version", "STRING", False),
    ("status", "STRING", False),
    ("at", "TIMESTAMP", False),
)
BUILD_CHECKS = ("status IN ('STARTED','SUCCEEDED')", "build >= 1")


def practice_silver(name: str) -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: a Silver table on Gold's list. Output: its description, for a made-up copy in practice."""
    part = next(p for p in silver_contract.tables() if p.full == f"silver.{name}")
    return silver_tables.silver_table(part)


def provision(run_sql, places: Places, practice_tables: tuple = ()) -> dict:
    """Makes sure every Gold schema and table exists.

    Input: a SQL runner, the places and, only for the practice area, the made-up Silver tables to
    create. Output: how many tables there are and how many were created. Raises
    objects.ProvisionError for a catalog this project did not make; it never creates one.
    """
    objects.ensure_catalog(run_sql, places.catalog, create=False)
    for name in dict.fromkeys((*places.schemas, *((places.silver,) if practice_tables else ()))):
        run_sql(f"CREATE SCHEMA IF NOT EXISTS {places.catalog}.{name}")
    wanted = [(places.table(t.name), schema.description(t.name)) for t in schema.tables()]
    wanted.append((places.table("build_log"), (list(BUILD_LOG), list(BUILD_CHECKS), True)))
    proof = schema.proof_table().name
    wanted.append((places.table(proof), schema.description(proof)))
    wanted += [(places.record(name), bronze_tables.describe(name)) for name in RECORDS]
    wanted.append((places.events, bronze_tables.describe("platform_event")))
    wanted += [(places.silver_table(name), practice_silver(name)) for name in practice_tables]
    present, created, added = {}, [], 0
    for full, description in wanted:
        folder = full.rsplit(".", 1)[0]
        if folder not in present:
            present[folder] = {row.get("tableName") for row in run_sql(f"SHOW TABLES IN {folder}")}
        if bronze_tables.ensure(run_sql, full, description, present[folder]):
            created.append(full)
        else:
            added += add_missing_columns(run_sql, full, description[0])
    return {"tables": len(wanted), "created": len(created), "columns_added": added}


def add_missing_columns(run_sql, full: str, columns: list[tuple[str, str, bool]]) -> int:
    """Adds the columns a table lacks, and nothing else: a table made by an earlier version keeps
    every column, row and rule it has (D-135).

    Input: the table's full name and the columns it should have. Output: how many were added. A
    column added to a table that already holds rows can only be empty for the old rows, so it is
    added as nullable even where a new table would not allow that.
    """
    have = {str(r["col_name"]).lower() for r in run_sql(f"DESCRIBE TABLE {full}") if r.get("col_name")}
    lacking = [(n, kind) for n, kind, _ in columns if n.lower() not in have]
    if lacking:
        listed = ", ".join(f"`{n}` {kind}" for n, kind in lacking)
        run_sql(f"ALTER TABLE {full} ADD COLUMNS ({listed})")
    return len(lacking)
