"""The tables Silver needs: created from the approved design, never dropped, replaced or emptied.

run_sql is any function that takes one SQL statement and returns its rows as dictionaries.
Silver tables are not append-only (the design lets a row be corrected later), but Silver itself
only ever adds rows.
"""

from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import objects
from aml_platform.silver import LINEAGE, Places, contract

RECORDS = ("pipeline_run", "data_quality_result")


def silver_table(part: contract.Part, data_model: str = "DM1") -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: a Silver table of the design and the data model. Output: its description with the lineage columns added."""
    columns, checks, append_only = contract.description(part.full, data_model)
    return [*columns, *LINEAGE], checks, append_only


def provision(run_sql, places: Places, bronze_feeds: tuple | None = None) -> dict:
    """Makes sure every schema and table this layer needs exists.

    Input: a SQL runner, the places and, only for the practice area, the feeds whose (made-up) Bronze
    tables are to be created too. Output: how many tables there are and how many were created.
    Raises objects.ProvisionError for a catalog this project did not make; it never creates one.
    """
    objects.ensure_catalog(run_sql, places.catalog, create=False)
    for schema in places.schemas:
        run_sql(f"CREATE SCHEMA IF NOT EXISTS {places.catalog}.{schema}")
    wanted = [(places.table(part.full), silver_table(part, places.data_model)) for part in contract.tables(places.data_model)]
    wanted.append(
        (places.quarantine, contract.description("silver_restricted.quarantine_record", places.data_model))
    )
    wanted += [(places.record(name), bronze_tables.describe(name)) for name in RECORDS]
    wanted.append((places.events, bronze_tables.describe("platform_event")))
    for feed in bronze_feeds or ():
        wanted.append((places.bronze_table(feed), bronze_tables.bronze_table(feed, places.data_model)))
    present, created = {}, []
    for full, description in wanted:
        schema = full.rsplit(".", 1)[0]
        if schema not in present:
            rows = run_sql(f"SHOW TABLES IN {schema}")
            present[schema] = {row.get("tableName") for row in rows}
        if bronze_tables.ensure(run_sql, full, description, present[schema]):
            created.append(full)
    return {"tables": len(wanted), "created": len(created)}


def record(spark, run_sql, places: Places, name: str, rows: list[dict]) -> None:
    """Adds rows to a record table ('pipeline_run', 'data_quality_result' or 'platform_event')."""
    bronze_tables.record(spark, run_sql, places, name, rows)
