"""Where findings, their evidence and the scores are kept: the designed tables typology_result,
typology_evidence and risk_score, with a few columns added here (D-127). Nothing is overwritten.

Lists are handed over as JSON text and turned back into lists inside the database, because values
must travel as data, never inside the command text.
"""

import hashlib
import json

from aml_platform import model
from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import objects
from aml_platform.gold import Places

# Added to the designed finding table: whose it is, how it was found, when, and from which Gold.
EXTRA = (
    ("customer_id", "STRING", True),
    ("account_id", "STRING", True),
    ("method", "STRING", False),
    ("detected_on", "DATE", False),
    ("supporting_indicators", "STRING", False),
    ("gold_build", "INT", False),
)
TABLES = ("typology_result", "typology_evidence", "risk_score", "screening_match")
RECORDS = ("pipeline_run", "data_quality_result")


def description(name: str) -> tuple[list[tuple[str, str, bool]], list[str], bool]:
    """Input: one of TABLES. Output: (columns, CHECK rules, append-only: never)."""
    table = model.tables()[f"gold.{name}"]
    columns = [(c["name"], c["type"], c["nullable"]) for c in table["columns"]]
    if name == "typology_result":
        columns += list(EXTRA)
    return columns, list(table["checks"]), False


def identifier(prefix: str, *parts) -> str:
    """Output: an id that is the same whenever the same thing is recorded again."""
    text = "|".join(str(p) for p in parts)
    return f"{prefix}_{hashlib.sha256(text.encode()).hexdigest()[:20].upper()}"


def provision(run_sql, places: Places) -> int:
    """Makes sure the detection tables and record tables exist. Output: how many were created.
    Raises objects.ProvisionError for a catalog this project did not make.
    """
    objects.ensure_catalog(run_sql, places.catalog, create=False)
    for schema in places.schemas:
        run_sql(f"CREATE SCHEMA IF NOT EXISTS {places.catalog}.{schema}")
    wanted = [(places.table(name), description(name)) for name in TABLES]
    wanted += [(places.record(name), bronze_tables.describe(name)) for name in RECORDS]
    wanted.append((places.events, bronze_tables.describe("platform_event")))
    present, created = {}, 0
    for full, found in wanted:
        folder = full.rsplit(".", 1)[0]
        if folder not in present:
            present[folder] = {row.get("tableName") for row in run_sql(f"SHOW TABLES IN {folder}")}
        created += bronze_tables.ensure(run_sql, full, found, present[folder])
    return created


def append(spark, run_sql, full: str, columns: list[tuple], rows: list[dict]) -> None:
    """Adds rows. A value of an ARRAY column is given as a list and travels as JSON text."""
    if not rows:
        return
    names = [c[0] for c in columns]
    kinds = {c[0]: c[1] for c in columns}

    def sent(name, value):
        """Output: a value as the text that travels."""
        if value is None:
            return None
        if isinstance(value, bool):
            return "1" if value else "0"  # read as yes or no by Spark and by the stand-in alike
        return json.dumps(value) if kinds[name].startswith("ARRAY") else str(value)

    values = [tuple(sent(n, row[n]) for n in names) for row in rows]
    schema = ", ".join(f"`{n}` STRING" for n in names)
    spark.createDataFrame(values, schema).createOrReplaceTempView("incoming_detection_records")

    def turned(name):
        """Output: the SQL giving a column its own type again."""
        kind = kinds[name]
        if kind == "STRING":
            return f"`{name}`"
        if kind.startswith("ARRAY"):
            return f"from_json(`{name}`, '{kind}') AS `{name}`"
        return f"try_cast(`{name}` AS {kind}) AS `{name}`"

    listed = ", ".join(f"`{n}`" for n in names)
    chosen = ", ".join(turned(n) for n in names)
    run_sql(f"INSERT INTO {full} ({listed}) SELECT {chosen} FROM incoming_detection_records")
