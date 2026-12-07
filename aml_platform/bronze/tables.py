"""The tables Bronze needs: how they are described, created and added to. Nothing here drops,
replaces, updates or deletes.

run_sql below is any function that takes one SQL statement and returns its rows as dictionaries.
"""

from aml_platform import model
from aml_platform.bronze import METADATA, STATUSES, Places, contract
from aml_platform.cloud import objects

# Not in the Phase 1 design: why a file was not loaded (approved with the Phase 3 plan, D-091).
INGEST_ERROR = (
    ("batch_id", "STRING", False),
    ("feed_name", "STRING", False),
    ("source_file", "STRING", False),
    ("error_type", "STRING", False),
    ("message", "STRING", False),
    ("occurred_at", "TIMESTAMP", False),
)
MODEL_RECORDS = {
    "ingest_batch": "monitoring.ingest_batch",
    "pipeline_run": "monitoring.pipeline_run",
    "data_quality_result": "monitoring.data_quality_result",
    "platform_event": "audit.platform_event",
}


def describe(name: str) -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: a record table's short name. Output: (columns, CHECK rules, whether append-only)."""
    if name == "ingest_error":
        return list(INGEST_ERROR), [], False
    table = model.tables()[MODEL_RECORDS[name]]
    columns = [(c["name"], c["type"], c["nullable"]) for c in table["columns"]]
    return columns, list(table["checks"]), bool(table["append_only"])


def bronze_table(feed: str, data_model: str = "DM1") -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: a feed and the data model. Output: the description of its Bronze table: source columns as text, then metadata."""
    source = [(column, "STRING", True) for column in contract.feeds(data_model)[feed]]
    listed = ", ".join(f"'{status}'" for status in STATUSES)
    return [*source, *METADATA], [f"ingestion_status IN ({listed})"], True


def create_statement(full: str, columns: list[tuple[str, str, bool]], append_only: bool) -> str:
    """Input: a full name and its columns. Output: the statement that creates the table.

    An append-only table refuses updates and deletes, so loaded rows cannot be changed later.
    """
    listed = ", ".join(f"`{n}` {kind}{'' if empty else ' NOT NULL'}" for n, kind, empty in columns)
    statement = f"CREATE TABLE {full} ({listed}) USING DELTA"
    if append_only:
        statement += " TBLPROPERTIES ('delta.appendOnly' = 'true')"
    return statement


def ensure(run_sql, full: str, description: tuple, existing: set[str]) -> bool:
    """Creates the table when missing, then adds whichever CHECK rules are missing.

    Input: the full name, its description and the names already in its schema. Output: True when
    created. The rules are checked separately so a run that stopped between the steps is completed.
    """
    columns, checks, append_only = description
    short = full.rsplit(".", 1)[1]
    created = short not in existing
    if created:
        run_sql(create_statement(full, columns, append_only))
        existing.add(short)
    present = {str(r.get("key", "")).lower() for r in run_sql(f"SHOW TBLPROPERTIES {full}")}
    for number, rule in enumerate(checks, 1):
        constraint = f"{short}_check_{number}"
        if f"delta.constraints.{constraint}" not in present:
            run_sql(f"ALTER TABLE {full} ADD CONSTRAINT {constraint} CHECK ({rule})")
    return created


def provision(run_sql, places: Places, volumes: list[str], feeds: tuple | None = None) -> dict:
    """Makes sure the schemas, volumes and tables of one set of places exist.

    Input: a SQL runner, the places, 'schema.volume' names and optionally which feeds need a table
    (default: all). Output: what was created. Raises
    objects.ProvisionError for a catalog this project did not make; it never creates a catalog.
    """
    objects.ensure_catalog(run_sql, places.catalog, create=False)
    for schema in dict.fromkeys((places.tables, places.records, places.audit)):
        run_sql(f"CREATE SCHEMA IF NOT EXISTS {places.catalog}.{schema}")
    for volume in volumes:
        run_sql(f"CREATE VOLUME IF NOT EXISTS {places.catalog}.{volume}")
    wanted = [
        (places.table(feed), bronze_table(feed, places.data_model))
        for feed in feeds or contract.feeds(places.data_model)
    ]
    records = ("ingest_batch", "ingest_error", "pipeline_run", "data_quality_result")
    wanted += [(places.record(name), describe(name)) for name in records]
    wanted.append((places.events, describe("platform_event")))
    present, created = {}, []
    for full, description in wanted:
        schema = full.rsplit(".", 1)[0]
        if schema not in present:
            rows = run_sql(f"SHOW TABLES IN {schema}")
            present[schema] = {row.get("tableName") for row in rows}
        if ensure(run_sql, full, description, present[schema]):
            created.append(full)
    return {"tables": len(wanted), "created": len(created)}


def append(spark, run_sql, full: str, columns: list[tuple], rows: list[dict]) -> None:
    """Adds rows to a record table. Values travel as data, never inside the SQL text."""
    if not rows:
        return
    names = [column[0] for column in columns]
    schema = ", ".join(f"`{name}` STRING" for name in names)
    values = [tuple(None if r[n] is None else str(r[n]) for n in names) for r in rows]
    spark.createDataFrame(values, schema).createOrReplaceTempView("incoming_bronze_records")
    typed = ", ".join(
        f"`{name}`" if kind == "STRING" else f"try_cast(`{name}` AS {kind}) AS `{name}`"
        for name, kind, *_ in columns
    )
    listed = ", ".join(f"`{name}`" for name in names)
    run_sql(f"INSERT INTO {full} ({listed}) SELECT {typed} FROM incoming_bronze_records")


def record(spark, run_sql, places: Places, name: str, rows: list[dict]) -> None:
    """Adds rows to one of the record tables, by its short name."""
    full = places.events if name == "platform_event" else places.record(name)
    append(spark, run_sql, full, describe(name)[0], rows)
